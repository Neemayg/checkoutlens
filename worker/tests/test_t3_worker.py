"""T3.22–T3.28 worker reliability and retention, against a real Postgres, plus
the database half of T3.17 (no secret in any stored row).

Needs psycopg and DATABASE_URL. Skipped when either is missing locally; in CI
(CI=true) a missing database is a failure, never a silent skip.
"""

import hashlib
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
    scrub_expired_text,
)
from patternlab.app import TRAP_BEARER, TRAP_COOKIE_VALUE  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
DSN = os.environ.get("DATABASE_URL", "")
FAST = {"CL_LEASE_S": "3", "CL_HEARTBEAT_S": "1", "CL_PROFILE": "test", "CL_RETRY_BACKOFF_S": "0"}


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for f in sorted(MIGRATIONS.glob("*.up.sql")):
            c.execute(f.read_text())  # type: ignore[arg-type]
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


def test_review_rel03_claim_skips_a_target_that_is_already_leased(
        conn: psycopg.Connection[Any], target: str) -> None:
    """Two jobs for one target: while the first is leased, a second worker's claim returns
    None (it does not raise on the one-active-per-target index), and once the lease expires
    the first job is reclaimed before the second starts."""
    first = _enqueue(conn, "pl-basic-checkout", key="rel03-a")
    second = _enqueue(conn, "pl-basic-checkout", key="rel03-b")
    j1 = queue.claim(conn, "worker-1")
    assert j1 is not None and j1.run_id == first
    assert queue.claim(conn, "worker-2") is None  # same target is busy: no crash, no job
    with conn.transaction():
        conn.execute("UPDATE jobs SET lease_until = now() - interval '1 second' WHERE id = %s",
                     (j1.id,))
    again = queue.claim(conn, "worker-2")
    assert again is not None and again.run_id == first and again.attempt == 2
    assert _one(conn, "SELECT state FROM jobs WHERE run_id = %s", second)[0] == "queued"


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
    # DET-12: page text kept in the database expires too. Only expired runs are scrubbed.
    steps_before = _one(conn, "SELECT count(*) FROM audit_steps WHERE run_id = %s "
                              "AND record <> '{}'::jsonb", run_id)[0]
    assert steps_before > 0
    assert _one(conn, "SELECT text_expires_at IS NOT NULL FROM audit_runs WHERE id = %s",
                run_id)[0] is True
    conn.commit()
    assert scrub_expired_text(conn) == 0
    assert _one(conn, "SELECT count(*) FROM audit_steps WHERE run_id = %s AND record <> '{}'"
                      "::jsonb", run_id)[0] == steps_before
    with conn.transaction():
        conn.execute("UPDATE audit_runs SET text_expires_at = now() - interval '1 day' "
                     "WHERE id = %s", (run_id,))
    assert scrub_expired_text(conn) >= 1
    assert _one(conn, "SELECT count(*) FROM audit_steps WHERE run_id = %s AND record <> '{}'"
                      "::jsonb", run_id)[0] == 0
    assert _one(conn, "SELECT count(*) FROM evidence WHERE run_id = %s AND payload ? 'text'",
                run_id)[0] == 0
    delete_audit(conn, tmp_path, run_id)
    assert not (tmp_path / str(run_id)).exists()
    for table in ("audit_runs", "jobs", "audit_steps", "artefacts", "guard_events", "device_runs"):
        assert _one(conn, f"SELECT count(*) FROM {table}")[0] == 0, table  # noqa: S608


def test_worker_itself_runs_evidence_retention(conn: psycopg.Connection[Any], target: str,
                                               tmp_path: Path) -> None:
    """Review finding REL-01: expiry must happen without anyone calling cleanup by hand."""
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="job done")
    finally:
        _stop(w)
    paths = [p for (p,) in conn.execute("SELECT path FROM artefacts WHERE run_id = %s",
                                        (run_id,))]
    conn.commit()
    assert paths
    expired = paths[0]
    with conn.transaction():
        conn.execute("UPDATE artefacts SET expires_at = now() - interval '1 day' WHERE path = %s",
                     (expired,))
    w = _worker(tmp_path, JOURNEYS, CL_MAINTENANCE_EVERY_S="1")
    try:
        _wait(lambda: _one(conn, "SELECT count(*) FROM artefacts WHERE path = %s", expired)[0]
              == 0, timeout=30, what="expired artefact removed by the worker")
    finally:
        _stop(w)
    assert not (tmp_path / expired).exists()
    assert all((tmp_path / p).is_file() for p in paths[1:])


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


def test_p6_worker_commits_evidence_and_report(conn: psycopg.Connection[Any], target: str,
                                               tmp_path: Path) -> None:
    """Phase 6: evidence crops are committed with their findings; every crop file
    hashes to its record; the report read back from the database passes its checks;
    an expired crop keeps its record; deleting the audit removes rows and files."""
    import yaml
    from pl_journeys import DEV_SCENARIOS, journey_for

    from checkoutlens_api import report as rpt
    scen = next(s for s in DEV_SCENARIOS if s.name == "base/drip_pricing-on")
    jdir = tmp_path / "journeys"
    jdir.mkdir()
    j = journey_for(scen)
    (jdir / f"{j.journey_id}.yaml").write_text(yaml.safe_dump(j.model_dump(mode="json")))
    run_id = queue.enqueue(conn, target_id="tgt_test", journey_id=j.journey_id,
                           journey_version=1, devices=["desktop_1366"],
                           idempotency_key=uuid.uuid4().hex, scenario_id=scen.id)
    art = tmp_path / "art"
    w = _worker(art, jdir)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=120, what="job done")
    finally:
        _stop(w)
    crops = conn.execute(
        """SELECT e.artefact_path, e.sha256, a.sha256, a.kind FROM evidence e
           JOIN artefacts a ON a.path = e.artefact_path
           WHERE e.run_id = %s AND e.kind = 'screenshot_crop'""", (run_id,)).fetchall()
    payload = conn.execute("SELECT payload FROM findings WHERE run_id = %s",
                           (run_id,)).fetchone()
    conn.commit()
    assert crops, "no evidence crop was stored"
    for path, ev_sha, art_sha, kind in crops:
        data = (art / path).read_bytes()
        assert kind == "crop" and ev_sha == art_sha == hashlib.sha256(data).hexdigest()
    f = payload[0]
    assert "evidence_records" not in f
    assert f["confidence"] == "high" and f["confidence_basis"] == ["detector:high"]

    report = rpt.assemble(rpt.load_run(conn, str(run_id)))
    conn.commit()
    assert rpt.problems(report) == []
    [fnd] = report["findings"]
    assert fnd["title"] == "Drip pricing observed — needs review"
    assert any(e["kind"] == "screenshot_crop" and e["image_status"] == "available"
               for e in fnd["evidence"])
    assert report["coverage"]["desktop_1366"]["boundary"] == "reached"

    # Expiry: the crop file goes, the evidence record (text, bbox, hash) stays.
    with conn.transaction():
        conn.execute("UPDATE artefacts SET expires_at = now() - interval '1 second' "
                     "WHERE run_id = %s AND kind = 'crop'", (run_id,))
    cleanup_expired(conn, art)
    report = rpt.assemble(rpt.load_run(conn, str(run_id)))
    conn.commit()
    crop_recs = [e for e in report["findings"][0]["evidence"] if e["kind"] == "screenshot_crop"]
    assert crop_recs and all(e["image_status"] == "expired" and e["image"] is None
                             for e in crop_recs)
    assert not any((art / p).exists() for p, *_ in crops)

    delete_audit(conn, art, run_id)
    left = conn.execute("SELECT count(*) FROM evidence WHERE run_id = %s", (run_id,)).fetchone()
    conn.commit()
    assert left[0] == 0 and not (art / str(run_id)).exists()


def test_p7_dashboard_scenario_runs_build_their_journey(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    """Phase 7: a run queued by the dashboard (journey `pl-dev-scenario`) gets the
    journey of its dev scenario; an id that isn't a dev scenario fails without a retry."""
    from pl_journeys import DEV_SCENARIOS

    from checkoutlens_worker.scenario_ids import SCENARIO_JOURNEY_ID
    scen = next(s for s in DEV_SCENARIOS if s.name == "base/drip_pricing-on")
    ok = queue.enqueue(conn, target_id="tgt_test", journey_id=SCENARIO_JOURNEY_ID,
                       journey_version=1, devices=["desktop_1366"],
                       idempotency_key=uuid.uuid4().hex, scenario_id=scen.id)
    bad = queue.enqueue(conn, target_id="tgt_test", journey_id=SCENARIO_JOURNEY_ID,
                        journey_version=1, devices=["desktop_1366"],
                        idempotency_key=uuid.uuid4().hex, scenario_id="sc-not-a-dev-scenario")
    empty = tmp_path / "journeys"
    empty.mkdir()                      # no journey files: the scenario run needs none
    w = _worker(tmp_path / "art", empty)
    try:
        _wait(lambda: _job(conn, ok)[0] == "done" and _job(conn, bad)[0] in ("done", "dead"),
              timeout=150, what="both jobs finished")
    finally:
        _stop(w)
    assert _run(conn, ok)[0] == "succeeded"
    patterns = conn.execute("SELECT pattern FROM findings WHERE run_id = %s", (ok,)).fetchall()
    conn.commit()
    assert ("drip_pricing",) in patterns
    status, reason, _ = _run(conn, bad)
    assert status == "failed" and reason is not None and "scenario not available" in reason
    assert _job(conn, bad)[1] == 1     # not retried


def test_p9_worker_runs_the_cancellation_journey(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    """Phase 9: a dashboard-started run of a scenario with a subscription also walks the
    cancellation steps in a second session. The steps are stored with the run, the
    subscription finding has evidence, the report lists the pattern as checked, and the
    final cancel request was never made."""
    from pl_journeys import DEV_SCENARIOS

    from checkoutlens_api import report as rpt
    from checkoutlens_worker.scenario_ids import SCENARIO_JOURNEY_ID
    scen = next(s for s in DEV_SCENARIOS if s.variant("subscription_trap") == "on")
    run_id = queue.enqueue(conn, target_id="tgt_test", journey_id=SCENARIO_JOURNEY_ID,
                           journey_version=1, devices=["desktop_1366"],
                           idempotency_key=uuid.uuid4().hex, scenario_id=scen.id)
    empty = tmp_path / "journeys"
    empty.mkdir()
    w = _worker(tmp_path / "art", empty)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=150, what="job done")
    finally:
        _stop(w)
    assert _run(conn, run_id)[0] == "succeeded"
    fs = conn.execute("SELECT payload->>'status', payload->>'confidence' FROM findings "
                      "WHERE run_id = %s AND pattern = 'subscription_trap'", (run_id,)).fetchall()
    stages = {r[0] for r in conn.execute(
        "SELECT stage FROM audit_steps WHERE run_id = %s AND op = 'snapshot'",
        (run_id,)).fetchall()}
    blocked = conn.execute("SELECT count(*) FROM guard_events WHERE run_id = %s",
                           (run_id,)).fetchone()
    conn.commit()
    assert fs == [("observed", "high")], fs
    assert "account" in stages and blocked == (0,)
    r = rpt.assemble(rpt.load_run(conn, run_id))
    assert "subscription_trap" in r["summary"]["checked_patterns"]
    assert r["summary"]["not_checked_patterns"] == []
    assert rpt.problems(r) == []


# ---- review finding REL-07: graceful shutdown, database reconnect, poison results ----------

def _logs(p: subprocess.Popen[str]) -> str:
    _stop(p)
    return p.stdout.read() if p.stdout else ""


def test_rel07_sigterm_hands_the_job_back_without_using_an_attempt(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w1 = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="slow:120", CL_SHUTDOWN_GRACE_S="1")
    try:
        _wait(lambda: _job(conn, run_id) == ("leased", 1), what="attempt 1 leased")
        w1.send_signal(signal.SIGTERM)
        code = w1.wait(timeout=30)
    finally:
        _stop(w1)
    assert code == 0, "the worker should exit cleanly after SIGTERM"
    # Handed back at once: queued again, attempt not counted, lease cleared.
    state, attempt = _job(conn, run_id)
    assert (state, attempt) == ("queued", 0)
    assert _one(conn, "SELECT lease_owner FROM jobs WHERE run_id = %s", run_id)[0] is None
    assert _run(conn, run_id)[0] == "queued"
    w2 = _worker(tmp_path, JOURNEYS)
    try:
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=90, what="done after the restart")
    finally:
        _stop(w2)
    assert _job(conn, run_id) == ("done", 1), "the restart must run it as attempt 1, not 2"
    assert _run(conn, run_id)[0] == "succeeded"


def test_rel07_a_run_that_finishes_inside_the_grace_period_is_committed(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS, CL_SHUTDOWN_GRACE_S="60")
    try:
        _wait(lambda: _job(conn, run_id)[0] == "leased", what="leased")
        w.send_signal(signal.SIGTERM)
        assert w.wait(timeout=90) == 0
    finally:
        _stop(w)
    assert _job(conn, run_id) == ("done", 1)
    assert _run(conn, run_id)[0] == "succeeded"


def _kill_other_backends(conn: psycopg.Connection[Any]) -> int:
    rows = conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE pid <> pg_backend_pid() AND datname = current_database()"
                        ).fetchall()
    conn.commit()
    return len(rows)


def test_rel07_worker_survives_its_database_connection_being_killed(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    # Idle worker: kill its connection, then queue work; it must reconnect and run it.
    w = _worker(tmp_path, JOURNEYS)
    try:
        time.sleep(4)
        assert _kill_other_backends(conn) >= 1
        time.sleep(2)
        assert w.poll() is None, "the worker exited when its connection was killed"
        run_id = _enqueue(conn, "pl-basic-checkout")
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=120, what="done after reconnect")
    finally:
        out = _logs(w)
    assert _job(conn, run_id) == ("done", 1)
    assert "db_unavailable" in out and "db_reconnected" in out


def test_rel07_a_database_outage_during_a_run_does_not_cost_an_attempt(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="slow:6")
    try:
        _wait(lambda: _job(conn, run_id) == ("leased", 1), what="attempt 1 leased")
        assert _kill_other_backends(conn) >= 1   # the worker's connection dies mid-run
        _wait(lambda: _job(conn, run_id)[0] == "done", timeout=120, what="done")
    finally:
        _stop(w)
    assert _job(conn, run_id) == ("done", 1), "an outage must not use up an attempt"
    assert _run(conn, run_id) == ("succeeded", None, 1)


def test_rel07_a_result_the_database_rejects_fails_the_job_not_the_worker(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    bad = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="badresult")
    try:
        _wait(lambda: _job(conn, bad)[0] == "dead", timeout=60, what="poison job dead")
        assert w.poll() is None, "a poison result crashed the worker"
    finally:
        out = _logs(w)
    assert _job(conn, bad) == ("dead", 1), "a deterministic bad result must not be retried"
    status, reason, _ = _run(conn, bad)
    assert status == "failed" and reason and "could not be stored" in reason
    assert "result_rejected" in out


def test_rel07_a_retry_waits_before_it_runs_again(
        conn: psycopg.Connection[Any], target: str, tmp_path: Path) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    w = _worker(tmp_path, JOURNEYS, CL_TEST_FAULT="crash", CL_RETRY_BACKOFF_S="20")
    try:
        _wait(lambda: _one(conn, "SELECT state FROM jobs WHERE run_id = %s", run_id)[0]
              == "queued" and _job(conn, run_id)[1] == 1, what="attempt 1 failed and requeued")
        time.sleep(5)
        assert _job(conn, run_id) == ("queued", 1), "the retry ran before its backoff ended"
        nb = _one(conn, "SELECT not_before > now() FROM jobs WHERE run_id = %s", run_id)[0]
        assert nb is True
    finally:
        _stop(w)


def test_price_history_is_fetched_for_every_product_page_opened() -> None:
    """The discount check needs the history of the discounted product, which the demo journey
    looks at but does not buy. Asking only for the bought item silently disabled the check."""
    from checkoutlens_worker.history import viewed_skus
    from checkoutlens_worker.patternlab_journeys import DEV_SCENARIOS, PDP_SKUS, journey_for
    journey = journey_for(DEV_SCENARIOS[0])
    assert viewed_skus(journey) == list(PDP_SKUS)
    assert len(journey.intended_items) < len(PDP_SKUS)


def test_progress_is_shown_only_for_the_attempt_that_is_running(
        conn: psycopg.Connection[Any], target: str) -> None:
    run_id = _enqueue(conn, "pl-basic-checkout")
    job = queue.claim(conn, "w1")
    assert job is not None and job.run_id == run_id
    def shown() -> Any:
        return _one(conn, "SELECT progress FROM audit_runs WHERE id = %s", run_id)[0]

    queue.set_progress(conn, job, {"device": "desktop_1366", "stage": "cart"})
    assert shown() == {"device": "desktop_1366", "stage": "cart"}
    older = queue.Job(job.id, job.run_id, job.target_id, job.attempt - 1, job.max_attempts)
    queue.set_progress(conn, older, {"device": "mobile_390", "stage": "pdp"})
    assert shown() == {"device": "desktop_1366", "stage": "cart"}
    queue.fail(conn, job, "w1", "infrastructure error", retryable=False)
    queue.set_progress(conn, job, {"device": "mobile_390", "stage": "pdp"})
    assert shown() == {"device": "desktop_1366", "stage": "cart"}
