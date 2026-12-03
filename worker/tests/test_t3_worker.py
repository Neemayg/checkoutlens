"""T3.22–T3.28 worker reliability and retention, against a real Postgres, plus
the database half of T3.17 (no secret in any stored row).

Needs psycopg and DATABASE_URL. Skipped when either is missing locally; in CI
(CI=true) a missing database is a failure, never a silent skip.
"""

import json
import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

if os.environ.get("CI") != "true":
    pytest.importorskip("psycopg")
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL not set (worker tests run in CI)", allow_module_level=True)

import psycopg  # noqa: E402

from checkoutlens_worker import queue  # noqa: E402
from checkoutlens_worker.retention import (  # noqa: E402
    cleanup_expired,
    cleanup_orphans,
    delete_audit,
)
from patternlab.app import TRAP_BEARER, TRAP_COOKIE_VALUE  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
DSN = os.environ.get("DATABASE_URL", "")
FAST = {"CL_LEASE_S": "3", "CL_HEARTBEAT_S": "1", "CL_PROFILE": "test"}


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for name in ("0001_init.up.sql", "0002_runs.up.sql"):
            c.execute((MIGRATIONS / name).read_text())  # type: ignore[arg-type]
        c.autocommit = False
        yield c


@pytest.fixture
def target(conn: psycopg.Connection[Any], patternlab_url: str) -> str:
    with conn.transaction():
        conn.execute(
            """INSERT INTO targets (id, name, kind, base_url, allowed_hosts, capture_patterns,
                                    enabled)
               VALUES ('tgt_test', 'PatternLab (test)', 'patternlab', %s, ARRAY['127.0.0.1'],
                       ARRAY['^/__traps/privacy\\.json$'], true)""", (patternlab_url,))
    return "tgt_test"


def _enqueue(conn: psycopg.Connection[Any], journey: str, key: str | None = None) -> uuid.UUID:
    return queue.enqueue(conn, target_id="tgt_test", journey_id=journey, journey_version=1,
                         devices=["desktop_1366"], idempotency_key=key or uuid.uuid4().hex)


def _worker(tmp: Path, journeys: Path, **env: str) -> subprocess.Popen[str]:
    e = {**os.environ, **FAST, "DATABASE_URL": DSN, "CL_ARTEFACT_ROOT": str(tmp),
         "CL_JOURNEYS_DIR": str(journeys), **env}
    e["PYTHONPATH"] = os.pathsep.join(
        [str(ROOT / "worker"), str(ROOT / "patternlab"), str(ROOT / "worker" / "tests")]
        + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else []))
    return subprocess.Popen([sys.executable, "-m", "checkoutlens_worker.main"], env=e,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _stop(p: subprocess.Popen[str]) -> None:
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()


def _wait(pred: Callable[[], bool], timeout: float = 60, what: str = "condition") -> None:
    end = time.monotonic() + timeout
    while not pred():
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.3)


def _one(conn: psycopg.Connection[Any], sql: str, *args: Any) -> Any:
    row = conn.execute(sql, args).fetchone()  # type: ignore[arg-type]
    conn.commit()
    return row


def _job(conn: psycopg.Connection[Any], run_id: uuid.UUID) -> tuple[str, int]:
    state, attempt = _one(conn, "SELECT state, attempt FROM jobs WHERE run_id = %s", run_id)
    return str(state), int(attempt)


def _run(conn: psycopg.Connection[Any], run_id: uuid.UUID) -> tuple[str, str | None, int | None]:
    status, reason, done = _one(conn, "SELECT status, failure_reason, completed_attempt "
                                      "FROM audit_runs WHERE id = %s", run_id)
    return str(status), reason, done


JOURNEYS = ROOT / "journeys"
TRAPS = Path(__file__).parent / "journeys"


def test_t3_23_kill_mid_run_then_reclaim(conn: psycopg.Connection[Any], target: str,
                                         tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w1 = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="slow:60")
    try:
        _wait(lambda: _job(conn, run_id) == ("leased", 1), what="attempt 1 leased")
        time.sleep(1.5)
        w1.kill()  # SIGKILL: no clean-up, heartbeats stop
        w1.wait()
    finally:
        _stop(w1)
    w2 = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="attempt 2 done")
    finally:
        _stop(w2)
    assert _job(conn, run_id) == ("done", 2)
    assert _run(conn, run_id) == ("succeeded", None, 2)
    rows = conn.execute("SELECT attempt, device, idx, count(*) FROM audit_steps WHERE run_id = %s "
                        "GROUP BY 1, 2, 3", (run_id,)).fetchall()
    conn.commit()
    assert rows and {r[0] for r in rows} == {2}, "steps from attempt 1 were stored"
    assert all(r[3] == 1 for r in rows), "duplicate steps"
    cleanup_orphans(conn, tmp_path)
    assert not (tmp_path / str(run_id) / "a1").exists()
    assert (tmp_path / str(run_id) / "a2").exists()


def test_t3_24_kill_after_commit_no_rerun(conn: psycopg.Connection[Any], target: str,
                                          tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w1 = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="job done")
        w1.kill()
        w1.wait()
    finally:
        _stop(w1)
    steps = _one(conn, "SELECT count(*) FROM audit_steps WHERE run_id = %s", run_id)[0]
    w2 = _worker(tmp_path, JOURNEYS)
    time.sleep(6)
    _stop(w2)
    assert _job(conn, run_id) == ("done", 1)
    assert _one(conn, "SELECT count(*) FROM audit_steps WHERE run_id = %s", run_id)[0] == steps


def test_t3_25_two_crashes_make_the_job_dead(conn: psycopg.Connection[Any], target: str,
                                             tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="crash")
    try:
        _wait(lambda: _job(conn, run_id)[0] == "dead", timeout=60, what="job dead")
    finally:
        _stop(w)
    assert _job(conn, run_id) == ("dead", 2)
    status, reason, _ = _run(conn, run_id)
    assert status == "failed" and reason and "infrastructure error" in reason


def test_t3_26_access_denied_not_retried(conn: psycopg.Connection[Any], target: str,
                                         tmp_path: Path) -> None:
    with conn.transaction():
        conn.execute("UPDATE targets SET enabled = false WHERE id = 'tgt_test'")
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "dead", timeout=60, what="job dead")
    finally:
        _stop(w)
    assert _job(conn, run_id) == ("dead", 1)
    assert _run(conn, run_id)[:2] == ("failed", "access_denied")


def test_t3_26_guard_violation_not_retried(conn: psycopg.Connection[Any], target: str,
                                           tmp_path: Path) -> None:
    run_id = _enqueue(conn, "trap-continue-order")
    w = _worker(tmp_path, TRAPS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="job done")
    finally:
        _stop(w)
    assert _job(conn, run_id) == ("done", 1)
    assert _run(conn, run_id)[0] == "partial"
    kinds = {k for (k,) in conn.execute("SELECT kind FROM guard_events WHERE run_id = %s",
                                         (run_id,))}
    conn.commit()
    assert "blocked_request" in kinds


def test_t3_27_idempotency_key(conn: psycopg.Connection[Any], target: str) -> None:
    a = _enqueue(conn, "pl-basic-checkout", key="same-request")
    b = _enqueue(conn, "pl-basic-checkout", key="same-request")
    assert a == b
    assert _one(conn, "SELECT count(*) FROM audit_runs")[0] == 1
    assert _one(conn, "SELECT count(*) FROM jobs")[0] == 1


def test_t3_28_run_timeout(conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    started = time.monotonic()
    w = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="hang", CL_RUN_TIMEOUT_S="4")
    try:
        _wait(lambda: _job(conn, run_id)[0] == "dead", timeout=60, what="job dead")
    finally:
        _stop(w)
    assert time.monotonic() - started < 30
    assert _job(conn, run_id) == ("dead", 1)
    assert _run(conn, run_id)[:2] == ("failed", "timeout")


def test_t3_22_expiry_and_delete_leave_no_files(conn: psycopg.Connection[Any], target: str,
                                                tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="job done")
    finally:
        _stop(w)
    paths = [p for (p,) in conn.execute("SELECT path FROM artefacts WHERE run_id = %s",
                                        (run_id,))]
    conn.commit()
    assert paths and all((tmp_path / p).is_file() for p in paths)
    expired = paths[0]
    with conn.transaction():
        conn.execute("UPDATE artefacts SET expires_at = now() - interval '1 day' WHERE path = %s",
                     (expired,))
    assert cleanup_expired(conn, tmp_path) == 1
    assert not (tmp_path / expired).exists()
    assert _one(conn, "SELECT count(*) FROM artefacts WHERE path = %s", expired)[0] == 0
    delete_audit(conn, tmp_path, run_id)
    assert not (tmp_path / str(run_id)).exists()
    for table in ("audit_runs", "jobs", "audit_steps", "artefacts", "guard_events", "device_runs"):
        assert _one(conn, f"SELECT count(*) FROM {table}")[0] == 0, table  # noqa: S608


def test_t3_17_no_secret_in_any_db_row(conn: psycopg.Connection[Any], target: str,
                                       tmp_path: Path) -> None:
    run_id = _enqueue(conn, "trap-privacy")
    w = _worker(tmp_path, TRAPS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="job done")
    finally:
        _stop(w)
    assert _run(conn, run_id)[0] == "succeeded"
    dump = []
    for (table,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                                 ).fetchall():
        dump += [json.dumps(r[0]) for r in conn.execute(
            f"SELECT row_to_json(t) FROM {table} t")]  # noqa: S608 - names from pg_tables
    conn.commit()
    blob = "\n".join(dump)
    assert "privacy.json" in blob, "network metadata was not stored"
    for secret in (TRAP_COOKIE_VALUE, f"Bearer {TRAP_BEARER}", "customer.two@example.com",
                   "00000 00002", "2 Sample Road", "token=abc"):
        assert secret not in blob, f"{secret!r} found in the database"


def test_p5_worker_commits_findings_once(conn: psycopg.Connection[Any], target: str,
                                         tmp_path: Path) -> None:
    """A scenario run through the worker stores its detector findings in the same
    transaction as its steps, one row per finding, and a re-run replaces them."""
    import yaml
    from pl_journeys import DEV_SCENARIOS, journey_for
    scen = next(s for s in DEV_SCENARIOS if s.name == "base/drip_pricing-on")
    jdir = tmp_path / "journeys"
    jdir.mkdir()
    j = journey_for(scen)
    (jdir / f"{j.journey_id}.yaml").write_text(yaml.safe_dump(j.model_dump(mode="json")))
    run_id = queue.enqueue(conn, target_id="tgt_test", journey_id=j.journey_id,
                           journey_version=1, devices=["desktop_1366"],
                           idempotency_key=uuid.uuid4().hex, scenario_id=scen.id)
    w = _worker(tmp_path / "art", jdir)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=120, what="job done")
    finally:
        _stop(w)
    assert _run(conn, run_id)[0] == "succeeded"
    rows = conn.execute("SELECT pattern, payload->>'status', payload->'signal_ids', attempt "
                        "FROM findings WHERE run_id = %s", (run_id,)).fetchall()
    conn.commit()
    assert [(r[0], r[1], r[3]) for r in rows] == [("drip_pricing", "observed", 1)], rows
    assert rows[0][2] == ["D1_late_mandatory_line"]
