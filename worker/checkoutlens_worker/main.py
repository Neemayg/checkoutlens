"""The worker loop: claim a job, run it in a child process under heartbeats and
a hard run timeout, then commit its results in one transaction.

Configuration (environment):
  DATABASE_URL       Postgres connection string (required)
  CL_ARTEFACT_ROOT   where artefact files go (default ./artefacts)
  CL_JOURNEYS_DIR    reviewed journey files (default ./journeys)
  CL_PROXY_SERVER    egress proxy, e.g. http://proxy:4750 (required outside the test profile)
  CL_PROFILE         production | dev | test (default production)
  CL_LEASE_S, CL_HEARTBEAT_S, CL_RUN_TIMEOUT_S   120 / 15 / 720 by default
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
                run_timeout_s=float(os.environ.get("CL_RUN_TIMEOUT_S", 720)))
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


def run_job(conn: psycopg.Connection[Any], cfg: Config, job: queue.Job,
            info: dict[str, str] | None = None) -> str:
    """Run one claimed job to an outcome. Returns a short outcome label.

    `info["category"]` is set to a fixed error category (never free text) for the log.
    """
    cat = info if info is not None else {}
    with tempfile.TemporaryDirectory(prefix="cl-run-") as tmp:
        spec_path, out_path = Path(tmp) / "spec.json", Path(tmp) / "result.json"
        try:
            spec_path.write_text(json.dumps(_spec(conn, cfg, job)))
        except FileNotFoundError as e:
            cat["category"] = "journey_not_found"
            return queue.fail(conn, job, cfg.owner, f"journey not found: {e.filename}", False)
        except LookupError as e:
            cat["category"] = "scenario_unavailable"
            return queue.fail(conn, job, cfg.owner, f"scenario not available: {e}", False)
        child = subprocess.Popen([sys.executable, "-m", "checkoutlens_worker.execute",
                                  "--spec", str(spec_path), "--out", str(out_path)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                 env=child_env())
        started = time.monotonic()
        next_beat = started + cfg.heartbeat_s
        while child.poll() is None:
            now = time.monotonic()
            if now - started > cfg.run_timeout_s:
                child.kill()
                child.wait()
                cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                cat["category"] = "timeout"
                return queue.fail(conn, job, cfg.owner, "timeout", retryable=False)
            if now >= next_beat:
                next_beat = now + cfg.heartbeat_s
                if not queue.heartbeat(conn, job, cfg.owner, cfg.lease_s):
                    child.kill()
                    child.wait()
                    cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
                    cat["category"] = "lease_lost"
                    return "lease_lost"
            time.sleep(0.2)
        err = scrub((child.stderr.read() if child.stderr else "").strip())[-300:]
        try:
            if child.returncode == EXIT_OK:
                queue.commit_result(conn, job, cfg.owner, json.loads(scrub(out_path.read_text())))
                return "committed"
            cleanup_incomplete_attempt(cfg.artefact_root, job.run_id, job.attempt)
            if child.returncode == EXIT_DENIED:
                cat["category"] = "access_denied"
                return queue.fail(conn, job, cfg.owner, "access_denied", retryable=False)
            cat["category"] = "infrastructure" if child.returncode == EXIT_INFRA else "runner_crash"
            reason = f"infrastructure error: {err}" if child.returncode == EXIT_INFRA else \
                f"runner crashed (exit {child.returncode}): {err}"
            return queue.fail(conn, job, cfg.owner, reason[:500], retryable=True)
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
    print(json.dumps({"event": "maintenance", "expired_artefacts": expired,
                      "orphan_attempt_dirs": orphans}), flush=True)


def serve(cfg: Config, once: bool = False, idle_s: float = 1.0) -> None:
    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    last_maint = -MAINTENANCE_EVERY_S
    with psycopg.connect(cfg.dsn) as conn:
        while not stop["now"]:
            if time.monotonic() - last_maint >= MAINTENANCE_EVERY_S:
                last_maint = time.monotonic()
                try:
                    maintenance(conn, cfg)
                except Exception as e:   # never let housekeeping stop audits
                    conn.rollback()
                    print(json.dumps({"event": "maintenance_failed",
                                      "error": type(e).__name__}), flush=True)
            job = queue.claim(conn, cfg.owner, cfg.lease_s)
            if job is None:
                if once:
                    return
                time.sleep(idle_s)
                continue
            started = time.monotonic()
            info: dict[str, str] = {}
            try:
                outcome = run_job(conn, cfg, job, info)
            except Exception:
                log_job(job, "crashed", "worker_exception", started)
                raise
            log_job(job, outcome, info.get("category"), started)
            if once:
                return


if __name__ == "__main__":
    serve(Config.from_env(), once="--once" in sys.argv)
