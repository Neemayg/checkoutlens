"""Job queue on Postgres (architecture §12).

- Claim with FOR UPDATE SKIP LOCKED; a job whose lease expired is claimable again.
- A heartbeat extends the lease every 15 s; a lost lease stops the run.
- All of a run's rows are written in ONE transaction that also marks the job
  done, and only if this worker still holds the lease. A crash before it leaves
  no rows; a crash after it leaves the job done.
- At most 2 attempts. Only infrastructure errors are retried.
"""

import os
import uuid
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

LEASE_S = 120
HEARTBEAT_S = 15

# Jobs whose lease expired after their final attempt are dead, not re-run.
SQL_SWEEP_EXHAUSTED = """
WITH dead AS (
    UPDATE jobs SET state = 'dead', lease_owner = NULL, lease_until = NULL,
                    last_error = coalesce(last_error, 'lease expired on the final attempt')
    WHERE state = 'leased' AND lease_until < now() AND attempt >= max_attempts
    RETURNING run_id, last_error)
UPDATE audit_runs r SET status = 'failed', failure_reason = d.last_error, finished_at = now()
FROM dead d WHERE r.id = d.run_id
"""

SQL_CLAIM = """
UPDATE jobs SET state = 'leased', lease_owner = %(owner)s,
                lease_until = now() + make_interval(secs => %(lease)s),
                heartbeat_at = now(), attempt = attempt + 1
WHERE id = (
    SELECT id FROM jobs
    WHERE ((state = 'queued' AND (not_before IS NULL OR not_before <= now()))
           OR (state = 'leased' AND lease_until < now() AND attempt < max_attempts))
      -- Skip targets that already have another leased job: the one-active-per-target index
      -- would reject the update (review finding REL-03). That job is reclaimed or swept first.
      AND NOT EXISTS (SELECT 1 FROM jobs j2
                      WHERE j2.target_id = jobs.target_id AND j2.state = 'leased'
                        AND j2.id <> jobs.id)
    ORDER BY created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING id, run_id, target_id, attempt, max_attempts
"""

SQL_HEARTBEAT = """
UPDATE jobs SET lease_until = now() + make_interval(secs => %(lease)s), heartbeat_at = now()
WHERE id = %(job)s AND lease_owner = %(owner)s AND state = 'leased' AND attempt = %(attempt)s
RETURNING id
"""

SQL_HOLD_LEASE = """
SELECT id FROM jobs
WHERE id = %(job)s AND lease_owner = %(owner)s AND state = 'leased' AND attempt = %(attempt)s
FOR UPDATE
"""


@dataclass(frozen=True)
class Job:
    id: uuid.UUID
    run_id: uuid.UUID
    target_id: str
    attempt: int
    max_attempts: int


class IdempotencyMismatch(Exception):
    """The Idempotency-Key was already used for a different request."""


class LeaseLost(Exception):
    """Another worker owns the job now; this attempt's results are discarded."""


def enqueue(conn: psycopg.Connection[Any], *, target_id: str, journey_id: str,
            journey_version: int, devices: list[str], idempotency_key: str,
            scenario_id: str | None = None,
            request_hash: str | None = None,
            user_id: uuid.UUID | None = None) -> uuid.UUID:
    """Create a run and its job, or return the existing run for the same key.

    If the key was first used with a different `request_hash`, raise IdempotencyMismatch."""
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO audit_runs (id, target_id, journey_id, journey_version, scenario_id,
                                       devices, idempotency_key, request_hash, user_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
            (uuid.uuid4(), target_id, journey_id, journey_version, scenario_id, devices,
             idempotency_key, request_hash, user_id)).fetchone()
        if row is None:
            existing = conn.execute("SELECT id, request_hash FROM audit_runs "
                                    "WHERE idempotency_key = %s", (idempotency_key,)).fetchone()
            if existing is None:  # the conflicting row was deleted in between
                raise LookupError(f"no run for idempotency key {idempotency_key!r}")
            if request_hash is not None and existing[1] not in (None, request_hash):
                raise IdempotencyMismatch(idempotency_key)
            return uuid.UUID(str(existing[0]))
        run_id = uuid.UUID(str(row[0]))
        conn.execute("INSERT INTO jobs (id, run_id, target_id) VALUES (%s, %s, %s)",
                     (uuid.uuid4(), run_id, target_id))
        return run_id


def claim(conn: psycopg.Connection[Any], owner: str, lease_s: int = LEASE_S) -> Job | None:
    """The next runnable job, or None. A race with another worker on the same target ends in
    None, not an exception (the caller simply polls again)."""
    try:
        return _claim(conn, owner, lease_s)
    except psycopg.errors.UniqueViolation:
        return None


def _claim(conn: psycopg.Connection[Any], owner: str, lease_s: int) -> Job | None:
    with conn.transaction():
        conn.execute(SQL_SWEEP_EXHAUSTED)
        row = conn.execute(SQL_CLAIM, {"owner": owner, "lease": lease_s}).fetchone()
        if row is None:
            return None
        job = Job(uuid.UUID(str(row[0])), uuid.UUID(str(row[1])), row[2], row[3], row[4])
        conn.execute("UPDATE audit_runs SET status = 'running', current_attempt = %s, "
                     "progress = NULL "
                     "WHERE id = %s", (job.attempt, job.run_id))
        return job


def heartbeat(conn: psycopg.Connection[Any], job: Job, owner: str,
              lease_s: int = LEASE_S) -> bool:
    with conn.transaction():
        return conn.execute(SQL_HEARTBEAT, {"lease": lease_s, "job": job.id, "owner": owner,
                                            "attempt": job.attempt}).fetchone() is not None


def set_progress(conn: psycopg.Connection[Any], job: Job, progress: dict[str, Any]) -> None:
    """Record where a running attempt is, for display. Ignored once the attempt is over."""
    with conn.transaction():
        conn.execute("UPDATE audit_runs SET progress = %s WHERE id = %s AND status = 'running' "
                     "AND current_attempt = %s", (Jsonb(progress), job.run_id, job.attempt))


def _hold(conn: psycopg.Connection[Any], job: Job, owner: str) -> None:
    if conn.execute(SQL_HOLD_LEASE, {"job": job.id, "owner": owner,
                                     "attempt": job.attempt}).fetchone() is None:
        raise LeaseLost(str(job.id))


def commit_result(conn: psycopg.Connection[Any], job: Job, owner: str,
                  result: dict[str, Any]) -> None:
    """Write every row of the run in one transaction and mark the job done."""
    with conn.transaction():
        _hold(conn, job, owner)
        rid, a = job.run_id, job.attempt
        for table in ("evidence", "audit_steps", "device_runs", "artefacts", "guard_events",
                      "findings"):
            conn.execute(f"DELETE FROM {table} WHERE run_id = %s", (rid,))  # noqa: S608 - fixed names
        for dev in result["devices"]:
            conn.execute(
                """INSERT INTO device_runs (run_id, attempt, device, status, boundary_reached,
                                            failure_reason, network)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (rid, a, dev["device"], dev["status"], dev["boundary_reached"],
                 dev["failure_reason"] or None, Jsonb(dev["network"])))
            for st in dev["steps"]:
                conn.execute(
                    """INSERT INTO audit_steps (run_id, attempt, device, idx, op, stage,
                                                redacted_url, ts, record)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, to_timestamp(%s), %s)""",
                    (rid, a, dev["device"], st["idx"], st["op"], st["stage"], st["url"],
                     st["ts"], Jsonb(st["snapshot"] or {})))
            for ev in dev["guard_events"]:
                conn.execute(
                    """INSERT INTO guard_events (run_id, attempt, device, step_idx, kind,
                                                 detail, ts)
                       VALUES (%s, %s, %s, %s, %s, %s, to_timestamp(%s))""",
                    (rid, a, dev["device"], ev["step_idx"], ev["kind"], ev["detail"], ev["ts"]))
            for fd in dev.get("findings", []):
                conn.execute(
                    """INSERT INTO findings (run_id, attempt, fingerprint, pattern, device, stage,
                                             payload)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    (rid, a, fd["fingerprint"], fd["pattern"], dev["device"], fd["stage"],
                     Jsonb({k: v for k, v in fd.items() if k != "evidence_records"})))
            for art in dev["artefacts"]:
                conn.execute(
                    """INSERT INTO artefacts (run_id, attempt, device, kind, path, sha256, bytes,
                                              redaction_version, contains_trace, expires_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, to_timestamp(%s))""",
                    (rid, a, dev["device"], art["kind"], art["path"], art["sha256"],
                     art["bytes"], art["redaction_version"], art["contains_trace"],
                     art["expires_at"]))
            for fd in dev.get("findings", []):
                for ev in fd.get("evidence_records", []):
                    conn.execute(
                        """INSERT INTO evidence (run_id, attempt, finding_fingerprint, kind,
                                                 artefact_path, sha256, redaction_version,
                                                 payload)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                        (rid, a, fd["fingerprint"], ev["kind"], ev["uri"], ev["sha256"],
                         ev["redaction_version"], Jsonb(ev["payload"])))
        conn.execute(
            """UPDATE audit_runs SET status = %s, failure_reason = %s, completed_attempt = %s,
                                     finished_at = now(),
                                     text_expires_at = now() + make_interval(secs => %s)
                   WHERE id = %s""",
            (result["status"], result.get("failure_reason") or None, a, TEXT_RETENTION_S, rid))
        conn.execute("UPDATE jobs SET state = 'done', lease_owner = NULL, lease_until = NULL "
                     "WHERE id = %s", (job.id,))


TEXT_RETENTION_S = int(os.environ.get("CL_TEXT_RETENTION_S", str(30 * 24 * 3600)))
RETRY_BACKOFF_S = int(os.environ.get("CL_RETRY_BACKOFF_S", "30"))


def release(conn: psycopg.Connection[Any], job: Job, owner: str) -> None:
    """Hand a job back because this worker is shutting down. The attempt is not used up: the
    next worker runs it as the same attempt number (review finding REL-07)."""
    with conn.transaction():
        _hold(conn, job, owner)
        conn.execute("UPDATE jobs SET state = 'queued', lease_owner = NULL, lease_until = NULL, "
                     "attempt = greatest(attempt - 1, 0), "
                     "last_error = 'released: worker shutting down' WHERE id = %s", (job.id,))
        conn.execute("UPDATE audit_runs SET status = 'queued' WHERE id = %s", (job.run_id,))


def fail(conn: psycopg.Connection[Any], job: Job, owner: str, reason: str,
         retryable: bool) -> str:
    """Record a failed attempt. Returns the job's new state ('queued' or 'dead').

    A retry waits RETRY_BACKOFF_S per attempt first, so a poison job cannot spin the worker."""
    with conn.transaction():
        _hold(conn, job, owner)
        if retryable and job.attempt < job.max_attempts:
            conn.execute("UPDATE jobs SET state = 'queued', lease_owner = NULL, "
                         "lease_until = NULL, last_error = %s, "
                         "not_before = now() + make_interval(secs => %s) WHERE id = %s",
                         (reason, RETRY_BACKOFF_S * job.attempt, job.id))
            conn.execute("UPDATE audit_runs SET status = 'queued' WHERE id = %s", (job.run_id,))
            return "queued"
        conn.execute("UPDATE jobs SET state = 'dead', lease_owner = NULL, lease_until = NULL, "
                     "last_error = %s WHERE id = %s", (reason, job.id))
        conn.execute("UPDATE audit_runs SET status = 'failed', failure_reason = %s, "
                     "finished_at = now() WHERE id = %s", (reason, job.run_id))
        return "dead"
