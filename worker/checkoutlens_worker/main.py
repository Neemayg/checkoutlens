"""The worker loop: claim a job, run it in a child process under heartbeats and
a hard run timeout, then commit its results in one transaction.

Configuration (environment):
  DATABASE_URL       Postgres connection string (required)
  CL_ARTEFACT_ROOT   where artefact files go (default ./artefacts)
  CL_JOURNEYS_DIR    reviewed journey files (default ./journeys)
  CL_PROXY_SERVER    egress proxy, e.g. http://proxy:4750 (required outside the test profile)
  CL_PROFILE         production | dev | test (default production)
  CL_LEASE_S, CL_HEARTBEAT_S, CL_RUN_TIMEOUT_S   120 / 15 / 720 by default
  CL_SHUTDOWN_GRACE_S  how long a running audit may finish after SIGTERM (default 60)
"""

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from checkoutlens_runner.journey import load_journey

from . import queue, retention
from .execute import EXIT_DENIED, EXIT_INFRA, EXIT_OK
from .retention import cleanup_incomplete_attempt
from .scenario_ids import SCENARIO_JOURNEY_ID


@dataclass
class Config:
    dsn: str
    artefact_root: Path = Path("artefacts")
    journeys_dir: Path = Path("journeys")
    proxy_server: str = ""
    profile: str = "production"
    lease_s: int = queue.LEASE_S
    heartbeat_s: float = queue.HEARTBEAT_S
    run_timeout_s: float = 720.0
    shutdown_grace_s: float = 60.0
    owner: str = field(default_factory=lambda: f"{socket.gethostname()}:{os.getpid()}:"
                                                f"{uuid.uuid4().hex[:6]}")

    @classmethod
    def from_env(cls) -> "Config":
        c = cls(dsn=os.environ["DATABASE_URL"],
                artefact_root=Path(os.environ.get("CL_ARTEFACT_ROOT", "artefacts")),
                journeys_dir=Path(os.environ.get("CL_JOURNEYS_DIR", "journeys")),
                proxy_server=os.environ.get("CL_PROXY_SERVER", ""),
                profile=os.environ.get("CL_PROFILE", "production"),
                lease_s=int(os.environ.get("CL_LEASE_S", queue.LEASE_S)),
                heartbeat_s=float(os.environ.get("CL_HEARTBEAT_S", queue.HEARTBEAT_S)),
                run_timeout_s=float(os.environ.get("CL_RUN_TIMEOUT_S", 720)),
                shutdown_grace_s=float(os.environ.get("CL_SHUTDOWN_GRACE_S", 60)))
        if c.profile != "test" and not c.proxy_server:
            raise SystemExit("CL_PROXY_SERVER is required outside the test profile: "
                             "the browser may only reach the network through the egress proxy")
        return c


def _spec(conn: psycopg.Connection[Any], cfg: Config, job: queue.Job) -> dict[str, Any]:
    run = conn.execute("SELECT journey_id, devices, scenario_id FROM audit_runs WHERE id = %s",
                       (job.run_id,)).fetchone()
    tgt = conn.execute("SELECT kind, base_url, allowed_hosts, capture_patterns, enabled "
                       "FROM targets WHERE id = %s", (job.target_id,)).fetchone()
    conn.commit()
    if run is None or tgt is None:
        raise LookupError(f"run {job.run_id} or target {job.target_id} is missing")
    journey_id, devices, scenario_id = run
    if journey_id == SCENARIO_JOURNEY_ID and scenario_id:
        # A dashboard-started PatternLab run: the journey is built for the run's
        # scenario. Only dev scenarios resolve; held-out ids raise LookupError.
        from checkoutlens_worker.patternlab_journeys import (
            cancellation_journey_for,
            dev_scenario,
            journey_for,
        )
        scen = dev_scenario(scenario_id)
        journey = journey_for(scen)
        cj = cancellation_journey_for(scen)
        account_journey = cj.model_dump(mode="json") if cj else None
    else:
        journey = load_journey(cfg.journeys_dir / f"{journey_id}.yaml")
        account_journey = None
    base_url = tgt[1].rstrip("/") + (f"/s/{scenario_id}" if scenario_id else "")
    return {"run_id": str(job.run_id), "attempt": job.attempt, "devices": list(devices),
            "journey": journey.model_dump(mode="json"), "account_journey": account_journey,
            "profile": cfg.profile,
            "artefact_root": str(cfg.artefact_root), "proxy_server": cfg.proxy_server,
            "trace": False,
            "target": {"kind": tgt[0], "base_url": base_url, "allowed_hosts": list(tgt[2]),
                       "capture_patterns": list(tgt[3]), "enabled": tgt[4]}}


# The browser child needs no database or sign-in secret: it writes a result file and the
# worker commits it. Leaving these out means a compromised page cannot read them from its
# own environment.
CHILD_ENV_DENY = ("DATABASE_URL", "CL_ADMIN_TOKEN", "POSTGRES_PASSWORD", "POSTGRES_USER")


def child_env(env: dict[str, str] | None = None) -> dict[str, str]:
    src = os.environ if env is None else env
    return {k: v for k, v in src.items() if k not in CHILD_ENV_DENY}


def scrub(text: str, env: dict[str, str] | None = None) -> str:
    """Remove the browser control endpoint (its path is a credential) from error text that
    would otherwise be stored in the database or shown in the dashboard."""
    e = os.environ if env is None else env
    ws = e.get("CL_BROWSER_WS", "")
    for secret in filter(None, (ws, ws.rsplit("/", 1)[-1] if ws else "")):
        text = text.replace(secret, "[redacted]")
    return text


def _read_progress(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)
RECONNECT_DELAYS_S = (0.0, 1.0, 2.0, 4.0, 8.0)


def run_job(conn: psycopg.Connection[Any], cfg: Config, job: queue.Job,
            info: dict[str, str] | None = None, *,
            stopping: Callable[[], float | None] = lambda: None,
            reconnect: Callable[[], psycopg.Connection[Any]] | None = None) -> str:
    """Run one claimed job to an outcome. Returns a short outcome label.

    `info["category"]` is set to a fixed error category (never free text) for the log.
    `stopping()` returns when SIGTERM arrived (monotonic seconds) or None; the audit may finish
    for cfg.shutdown_grace_s, after which it is handed back without using up an attempt.
    `reconnect()` gives a fresh connection after a database outage (review REL-07).
    """
    cat = info if info is not None else {}
    live = {"conn": conn}

    def db(fn: Callable[[psycopg.Connection[Any]], Any]) -> Any:
        """Run a database call, reconnecting with backoff if the connection was lost."""
        last: Exception | None = None
        for delay in RECONNECT_DELAYS_S:
            if delay:
                time.sleep(delay)
            try:
                if live["conn"].closed:
                    raise psycopg.OperationalError("connection closed")
                return fn(live["conn"])
            except DB_ERRORS as e:
                last = e
                if reconnect is None:
                    raise
                try:
                    live["conn"].close()
                except Exception:  # noqa: S110 - already broken
                    pass
                try:
                    live["conn"] = reconnect()
                except DB_ERRORS as e2:
                    last = e2
        raise last if last is not None else psycopg.OperationalError("no connection")

    with tempfile.TemporaryDirectory(prefix="cl-run-") as tmp:
        spec_path, out_path = Path(tmp) / "spec.json", Path(tmp) / "result.json"
        try:
            spec_path.write_text(json.dumps(_spec(live["conn"], cfg, job)))
        except FileNotFoundError as e:
            cat["category"] = "journey_not_found"
            why = f"journey not found: {e.filename}"
            return str(db(lambda c: queue.fail(c, job, cfg.owner, why, False)))
        except LookupError as e:
            cat["category"] = "scenario_unavailable"
            why = f"scenario not available: {e}"
            return str(db(lambda c: queue.fail(c, job, cfg.owner, why, False)))
        child = subprocess.Popen([sys.executable, "-m", "checkoutlens_worker.execute",
                                  "--spec", str(spec_path), "--out", str(out_path)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                 env=child_env())
        started = time.monotonic()
        next_beat = started + cfg.heartbeat_s
        progress_path, shown = Path(tmp) / "progress.json", ""
        try:
            while child.poll() is None:
                now = time.monotonic()
                asked = stopping()
                if asked is not None and now - asked > cfg.shutdown_grace_s:
                    child.kill()
                    child.wait()
                    cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                    cat["category"] = "shutdown_released"
                    try:
                        db(lambda c: queue.release(c, job, cfg.owner))
                    except (queue.LeaseLost, *DB_ERRORS):
                        pass   # the lease expires and the job is reclaimed; nothing else to do
                    return "released"
                if now - started > cfg.run_timeout_s:
                    child.kill()
                    child.wait()
                    cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                    cat["category"] = "timeout"
                    return str(db(lambda c: queue.fail(c, job, cfg.owner, "timeout",
                                                       retryable=False)))
                if now >= next_beat:
                    next_beat = now + cfg.heartbeat_s
                    try:
                        beat = db(lambda c: queue.heartbeat(c, job, cfg.owner, cfg.lease_s))
                    except DB_ERRORS:
                        beat = True   # database unreachable: the run itself is healthy; keep it
                        print(json.dumps({"event": "heartbeat_db_unavailable"}), flush=True)
                    if not beat:
                        child.kill()
                        child.wait()
                        cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                        cat["category"] = "lease_lost"
                        return "lease_lost"
                if (text := _read_progress(progress_path)) and text != shown:
                    shown = text
                    try:   # display only: a lost update must never disturb the run
                        queue.set_progress(live["conn"], job, json.loads(text))
                    except psycopg.Error:
                        pass
                time.sleep(0.2)
        except BaseException:
            if child.poll() is None:
                child.kill()
                child.wait()
            raise
        err = scrub((child.stderr.read() if child.stderr else "").strip())[-300:]
        try:
            if child.returncode == EXIT_OK:
                try:
                    result = json.loads(scrub(out_path.read_text()))
                    db(lambda c: queue.commit_result(c, job, cfg.owner, result))
                    return "committed"
                except (queue.LeaseLost, *DB_ERRORS):
                    raise
                except Exception as e:  # a result the database rejects is deterministic: no retry
                    cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                    cat["category"] = "result_rejected"
                    why = f"result could not be stored ({type(e).__name__})"
                    return str(db(lambda c: queue.fail(c, job, cfg.owner, why, retryable=False)))
            cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
            if child.returncode == EXIT_DENIED:
                cat["category"] = "access_denied"
                return str(db(lambda c: queue.fail(c, job, cfg.owner, "access_denied",
                                                   retryable=False)))
            cat["category"] = "infrastructure" if child.returncode == EXIT_INFRA else "runner_crash"
            reason = f"infrastructure error: {err}" if child.returncode == EXIT_INFRA else \
                f"runner crashed (exit {child.returncode}): {err}"
            return str(db(lambda c: queue.fail(c, job, cfg.owner, reason[:500], retryable=True)))
        except queue.LeaseLost:
            cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
            cat["category"] = "lease_lost"
            return "lease_lost"


def log_job(job: queue.Job, outcome: str, category: str | None, started: float) -> str:
    """One JSON line per finished attempt. Fixed fields only: IDs, counts, a category.

    No error text (it can carry URLs or page content), no paths, no tokens, no DSN.
    """
    line = json.dumps({
        "event": "job", "job_id": str(job.id), "run_id": str(job.run_id),
        "target": job.target_id, "attempt": job.attempt, "max_attempts": job.max_attempts,
        "status": outcome, "will_retry": outcome == "queued",
        "error_category": category, "ms": round((time.monotonic() - started) * 1000, 1)})
    print(line, flush=True)
    return line


MAINTENANCE_EVERY_S = float(os.environ.get("CL_MAINTENANCE_EVERY_S", "600"))


def maintenance(conn: psycopg.Connection[Any], cfg: Config) -> None:
    """Evidence retention (review finding REL-01): delete expired artefacts and their files,
    and attempt directories no committed run uses. Runs between jobs, never during one."""
    expired = retention.cleanup_expired(conn, cfg.artefact_root)
    orphans = retention.cleanup_orphans(conn, cfg.artefact_root, min_age_s=900)
    scrubbed = retention.scrub_expired_text(conn)
    bills, sessions = retention.expire_accounts_data(conn)
    print(json.dumps({"event": "maintenance", "expired_artefacts": expired,
                      "text_scrubbed_runs": scrubbed, "expired_bills": bills,
                      "expired_sessions": sessions,
                      "orphan_attempt_dirs": orphans}), flush=True)


CONNECT_DELAYS_S = (1.0, 2.0, 5.0, 10.0, 30.0)


def serve(cfg: Config, once: bool = False, idle_s: float = 1.0) -> None:
    """Claim and run jobs until SIGTERM. A lost database connection is not fatal: the worker
    reconnects with backoff and carries on (review REL-07)."""
    stop: dict[str, float | None] = {"at": None}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(at=time.monotonic()))
    last_maint = -MAINTENANCE_EVERY_S
    conn: psycopg.Connection[Any] | None = None
    failures = 0

    def reconnect() -> psycopg.Connection[Any]:
        return psycopg.connect(cfg.dsn)

    def wait(seconds: float) -> None:
        end = time.monotonic() + seconds
        while stop["at"] is None and time.monotonic() < end:
            time.sleep(0.2)

    try:
        while stop["at"] is None:
            try:
                if conn is None or conn.closed:
                    conn = reconnect()
                    if failures:
                        print(json.dumps({"event": "db_reconnected", "after_failures": failures}),
                              flush=True)
                    failures = 0
                if time.monotonic() - last_maint >= MAINTENANCE_EVERY_S:
                    last_maint = time.monotonic()
                    try:
                        maintenance(conn, cfg)
                    except DB_ERRORS:
                        raise
                    except Exception as e:   # never let housekeeping stop audits
                        conn.rollback()
                        print(json.dumps({"event": "maintenance_failed",
                                          "error": type(e).__name__}), flush=True)
                job = queue.claim(conn, cfg.owner, cfg.lease_s)
                if job is None:
                    if once:
                        return
                    wait(idle_s)
                    continue
                started = time.monotonic()
                info: dict[str, str] = {}
                try:
                    outcome = run_job(conn, cfg, job, info, stopping=lambda: stop["at"],
                                      reconnect=reconnect)
                except DB_ERRORS:
                    log_job(job, "db_unavailable", "db_unavailable", started)
                    raise
                except queue.LeaseLost:
                    log_job(job, "lease_lost", "lease_lost", started)
                    continue
                except Exception as e:
                    log_job(job, "crashed", "worker_exception", started)
                    try:   # a poison job must not crash the worker in a loop
                        queue.fail(conn, job, cfg.owner,
                                   f"internal worker error ({type(e).__name__})", True)
                    except Exception:  # noqa: S110 - the lease will expire; the sweep handles it
                        pass
                    continue
                log_job(job, outcome, info.get("category"), started)
                if once:
                    return
            except DB_ERRORS as e:
                if once:
                    raise
                failures += 1
                delay = CONNECT_DELAYS_S[min(failures - 1, len(CONNECT_DELAYS_S) - 1)]
                print(json.dumps({"event": "db_unavailable", "error": type(e).__name__,
                                  "retry_in_s": delay}), flush=True)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: S110 - already broken
                        pass
                    conn = None
                wait(delay)
    finally:
        if conn is not None and not conn.closed:
            conn.close()


if __name__ == "__main__":
    serve(Config.from_env(), once="--once" in sys.argv)
