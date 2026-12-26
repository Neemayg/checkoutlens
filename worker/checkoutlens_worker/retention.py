"""Retention and deletion (architecture §11): every artefact expires; deleting
an audit removes its rows and its files; files of incomplete attempts are removed."""

import shutil
import time
import uuid
from pathlib import Path
from typing import Any

import psycopg


def _safe_dir(root: Path, *parts: str) -> Path:
    d = (root / Path(*parts)).resolve()
    if root.resolve() not in d.parents:
        raise ValueError(f"refusing to delete outside the artefact root: {d}")
    return d


def cleanup_incomplete_attempt(root: Path, run_id: uuid.UUID, attempt: int) -> None:
    d = _safe_dir(root, str(run_id), f"a{attempt}")
    shutil.rmtree(d, ignore_errors=True)


def cleanup_expired(conn: psycopg.Connection[Any], root: Path) -> int:
    """Delete expired artefact rows and their files. Returns how many were removed."""
    with conn.transaction():
        rows = conn.execute("DELETE FROM artefacts WHERE expires_at < now() RETURNING path"
                            ).fetchall()
    for (path,) in rows:
        f = (root / path).resolve()
        if root.resolve() in f.parents:
            f.unlink(missing_ok=True)
    return len(rows)


def scrub_expired_text(conn: psycopg.Connection[Any]) -> int:
    """Blank the page text kept in the database once its run's text has expired: step records
    (ARIA and DOM extracts) and the quoted row text in evidence payloads. The findings
    themselves and their hashes stay until the audit is deleted. Returns runs scrubbed."""
    with conn.transaction():
        runs = [r for (r,) in conn.execute(
            "SELECT id FROM audit_runs WHERE text_expires_at < now()").fetchall()]
        for rid in runs:
            conn.execute("UPDATE audit_steps SET record = '{}'::jsonb WHERE run_id = %s "
                         "AND record <> '{}'::jsonb", (rid,))
            conn.execute("UPDATE evidence SET payload = payload - 'text' WHERE run_id = %s "
                         "AND payload ? 'text'", (rid,))
            conn.execute("UPDATE audit_runs SET text_expires_at = NULL WHERE id = %s", (rid,))
    return len(runs)


# Pasted bills and sign-in sessions (migration 0012). The worker's role can see only the date.
SQL_EXPIRE_BILLS = "DELETE FROM bill_checks WHERE expires_at < now()"
SQL_EXPIRE_SESSIONS = "DELETE FROM sessions WHERE expires_at < now()"


def expire_accounts_data(conn: psycopg.Connection[Any]) -> tuple[int, int]:
    """Delete expired bills and sessions. Returns how many of each."""
    with conn.transaction():
        return (conn.execute(SQL_EXPIRE_BILLS).rowcount, conn.execute(SQL_EXPIRE_SESSIONS).rowcount)


def cleanup_orphans(conn: psycopg.Connection[Any], root: Path, min_age_s: float = 0) -> int:
    """Remove attempt directories that hold no committed run's files. Directories touched in
    the last `min_age_s` seconds are left alone, so another worker's in-progress attempt that
    started after the job snapshot below is not removed."""
    keep = {(str(r), f"a{a}") for r, a in conn.execute(
        "SELECT id, completed_attempt FROM audit_runs WHERE completed_attempt IS NOT NULL")}
    active = {str(r) for (r,) in conn.execute(
        "SELECT run_id FROM jobs WHERE state IN ('queued', 'leased')")}
    conn.commit()
    removed = 0
    if not root.exists():
        return 0
    for run_dir in root.iterdir():
        if not run_dir.is_dir() or run_dir.name in active:
            continue
        for att in run_dir.iterdir():
            if min_age_s and time.time() - att.stat().st_mtime < min_age_s:
                continue
            if (run_dir.name, att.name) not in keep:
                shutil.rmtree(att, ignore_errors=True)
                removed += 1
        if not any(run_dir.iterdir()):
            run_dir.rmdir()
    return removed


def delete_audit(conn: psycopg.Connection[Any], root: Path, run_id: uuid.UUID) -> None:
    """Delete a run's rows (cascading to jobs, steps, artefacts, findings) and files."""
    d = _safe_dir(root, str(run_id))
    with conn.transaction():
        conn.execute("DELETE FROM audit_runs WHERE id = %s", (run_id,))
    shutil.rmtree(d, ignore_errors=True)
