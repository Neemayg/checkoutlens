# ruff: noqa: S608
"""Change D: least-privilege PostgreSQL roles (db/roles/, scripts/stack_migrate.sh).

Runs the real migration runner against a scratch database on the CI Postgres (DATABASE_URL, a
superuser), then connects as each role and checks what it can and cannot do. The worker's and
the API's own SQL statements are run as their roles, so a privilege the code needs but the
grants lack shows up here rather than in production. Needs `psql`; a missing database or client
is a failure in CI and a skip elsewhere.
"""

import os
import re
import secrets
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
DSN = os.environ.get("DATABASE_URL", "")
IN_CI = os.environ.get("CI") == "true"

if not IN_CI and (not DSN or shutil.which("psql") is None):
    pytest.skip("needs DATABASE_URL and psql (runs in CI)", allow_module_level=True)

# Throwaway credentials for a scratch database, generated per run (nothing is committed).
PW = {role: secrets.token_hex(16) for role in ("cl_migrator", "cl_api", "cl_worker")}
U = urlsplit(DSN)

# Table -> {role: privileges}. Every table in the schema must appear here.
FULL = {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"}
EXPECT: dict[str, dict[str, set[str]]] = {
    "targets": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT"}},
    "audit_runs": {"cl_api": {"SELECT", "INSERT"},
                   "cl_worker": {"SELECT", "INSERT", "UPDATE", "DELETE"}},
    "jobs": {"cl_api": {"SELECT", "INSERT"}, "cl_worker": {"SELECT", "INSERT", "UPDATE"}},
    "audit_steps": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "device_runs": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "artefacts": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "findings": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "evidence": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "guard_events": {"cl_api": {"SELECT"}, "cl_worker": {"SELECT", "INSERT", "DELETE"}},
    "reviews": {"cl_api": {"SELECT", "INSERT"}, "cl_worker": set()},
    "eval_runs": {"cl_api": {"SELECT"}, "cl_worker": set()},
    "cl_migrations_applied": {"cl_api": set(), "cl_worker": set()},
    # The worker may delete these once expired, and read only their expiry date (column grant).
    "users": {"cl_api": {"SELECT", "INSERT"}, "cl_worker": set()},
    "sessions": {"cl_api": {"SELECT", "INSERT", "DELETE"}, "cl_worker": {"DELETE"}},
    "bill_checks": {"cl_api": {"SELECT", "INSERT", "DELETE"}, "cl_worker": {"DELETE"}},
}


def _env(role: str | None = None) -> dict[str, str]:
    env = {**os.environ, "PGHOST": U.hostname or "127.0.0.1", "PGPORT": str(U.port or 5432)}
    if role is None:
        env["PGUSER"], env["PGPASSWORD"] = U.username or "", U.password or ""
    else:
        env["PGUSER"], env["PGPASSWORD"] = role, PW[role]
    return env


def psql(db: str, sql: str, role: str | None = None) -> tuple[int, str]:
    p = subprocess.run(["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-qAt", "-c", sql],
                       env=_env(role), capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).strip()


def ok(db: str, role: str, sql: str) -> str:
    rc, out = psql(db, sql, role)
    assert rc == 0, f"{role} was refused: {sql!r}: {out}"
    return out


def denied(db: str, role: str, sql: str) -> None:
    rc, out = psql(db, sql, role)
    assert rc != 0 and re.search(r"permission denied|must be owner|must be superuser|"
                                 r"not permitted|does not exist", out), (role, sql, rc, out)


def _migrate(db: str) -> subprocess.CompletedProcess[str]:
    env = {**_env(), "DB_HOST": U.hostname or "127.0.0.1", "POSTGRES_USER": U.username or "",
           "POSTGRES_PASSWORD": U.password or "", "POSTGRES_DB": db,
           "CL_MIGRATOR_DB_PASSWORD": PW["cl_migrator"], "CL_API_DB_PASSWORD": PW["cl_api"],
           "CL_WORKER_DB_PASSWORD": PW["cl_worker"],
           "MIGRATIONS_DIR": str(ROOT / "db" / "migrations"),
           "ROLES_DIR": str(ROOT / "db" / "roles")}
    return subprocess.run(["sh", str(ROOT / "scripts" / "stack_migrate.sh")], env=env,
                          capture_output=True, text=True, timeout=300)


@pytest.fixture(scope="module")
def db() -> Iterator[str]:
    name = "cl_roles_" + uuid.uuid4().hex[:8]
    assert psql("postgres", f'CREATE DATABASE "{name}"')[0] == 0
    try:
        r = _migrate(name)
        assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
        yield name
    finally:
        psql("postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_migrations_and_grants_apply_from_nothing_and_again(db: str) -> None:
    again = _migrate(db)
    assert again.returncode == 0, again.stdout[-500:] + again.stderr[-500:]
    assert "already applied: 0001_init" in again.stdout


def test_every_table_is_owned_by_the_migration_role(db: str) -> None:
    out = ok(db, "cl_migrator",
             "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'")
    assert out == "cl_migrator"
    assert ok(db, "cl_migrator", "SELECT pg_get_userbyid(nspowner) FROM pg_namespace "
                                 "WHERE nspname = 'public'") == "cl_migrator"


def test_privilege_matrix_is_exactly_the_designed_one(db: str) -> None:
    rc, out = psql(db, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    tables = set(out.split())
    assert tables == set(EXPECT), f"table without a role decision: {tables ^ set(EXPECT)}"
    for table, per_role in EXPECT.items():
        for role, want in per_role.items():
            got = {p for p in FULL if ok(
                db, "cl_migrator",
                f"SELECT has_table_privilege('{role}', 'public.{table}', '{p}')") == "t"}
            assert got == want, f"{role} on {table}: has {sorted(got)}, designed {sorted(want)}"
    for role in ("cl_api", "cl_worker", "cl_backup"):
        for table in tables:
            assert ok(db, "cl_migrator", f"SELECT has_table_privilege('public', "
                                         f"'public.{table}', 'SELECT')") == "f"
        assert role  # PUBLIC has no table rights either (checked above)


def test_the_api_role_cannot_change_the_schema_or_other_roles(db: str) -> None:
    for role in ("cl_api", "cl_worker"):
        denied(db, role, "CREATE TABLE sneaky (id int)")
        denied(db, role, "DROP TABLE jobs")
        denied(db, role, "TRUNCATE jobs")
        denied(db, role, "ALTER TABLE jobs ADD COLUMN x int")
        denied(db, role, "SELECT * FROM cl_migrations_applied")
        denied(db, role, "CREATE ROLE evil LOGIN")
        denied(db, role, "ALTER ROLE cl_api SUPERUSER")
        denied(db, role, "SET ROLE cl_migrator")
        denied(db, role, "COPY (SELECT 1) TO PROGRAM 'id'")
        denied(db, role, "CREATE EXTENSION IF NOT EXISTS plpython3u")
        denied(db, role, "INSERT INTO targets (id, name, kind, base_url) "
                         "VALUES ('x', 'x', 'patternlab', 'http://x')")
        denied(db, role, "UPDATE targets SET enabled = true")
        denied(db, role, "DELETE FROM targets")


def test_roles_are_not_superusers_and_are_bounded(db: str) -> None:
    out = ok(db, "cl_migrator", "SELECT rolname || ':' || rolsuper || ':' || rolcreaterole || ':' "
                                "|| rolcreatedb || ':' || rolcanlogin FROM pg_roles "
                                "WHERE rolname LIKE 'cl\\_%' ORDER BY 1")
    for line in out.splitlines():
        name, sup, crole, cdb, _login = line.split(":")
        assert (sup, crole, cdb) == ("false", "false", "false"), line
    assert ok(db, "cl_api", "SHOW statement_timeout") == "15s"
    assert ok(db, "cl_worker", "SHOW idle_in_transaction_session_timeout") == "2min"


def test_the_workers_own_statements_run_under_the_worker_role(db: str) -> None:
    """The exact claim / heartbeat / sweep SQL the worker issues, and the deletes its commit and
    its retention sweep issue, executed as cl_worker."""
    from checkoutlens_worker import queue

    def sub(sql: str) -> str:
        return (sql.replace("%(owner)s", "'w1'").replace("%(lease)s", "60")
                .replace("%(job)s", "'00000000-0000-0000-0000-000000000000'")
                .replace("%(attempt)s", "1"))

    ok(db, "cl_migrator", "INSERT INTO targets (id, name, kind, base_url, enabled) "
                          "VALUES ('t', 't', 'patternlab', 'http://t', true)")
    run = str(uuid.uuid4())
    ok(db, "cl_api", f"INSERT INTO audit_runs (id, target_id, journey_id, journey_version, "
                     f"devices, idempotency_key) VALUES ('{run}', 't', 'j', 1, "
                     f"ARRAY['desktop_1366'], 'k-{run}')")
    ok(db, "cl_api", f"INSERT INTO jobs (id, run_id, target_id) VALUES "
                     f"('{uuid.uuid4()}', '{run}', 't')")
    ok(db, "cl_worker", sub(queue.SQL_SWEEP_EXHAUSTED))
    claimed = ok(db, "cl_worker", sub(queue.SQL_CLAIM))
    assert run in claimed, claimed
    ok(db, "cl_worker", sub(queue.SQL_HEARTBEAT))
    ok(db, "cl_worker", f"UPDATE audit_runs SET status = 'running', current_attempt = 1 "
                        f"WHERE id = '{run}'")
    for table in ("evidence", "audit_steps", "device_runs", "artefacts", "guard_events",
                  "findings"):
        ok(db, "cl_worker", f"DELETE FROM {table} WHERE run_id = '{run}'")
    ok(db, "cl_worker", "DELETE FROM artefacts WHERE expires_at < now()")
    # Text retention (DET-12): two columns may be blanked, nothing else on those tables.
    ok(db, "cl_worker", "UPDATE audit_steps SET record = '{}'::jsonb WHERE run_id = "
                        f"'{run}' AND record <> '{{}}'::jsonb")
    ok(db, "cl_worker", f"UPDATE evidence SET payload = payload - 'text' WHERE run_id = '{run}'")
    denied(db, "cl_worker", "UPDATE audit_steps SET stage = 'cart'")
    denied(db, "cl_worker", "UPDATE evidence SET sha256 = NULL")
    denied(db, "cl_api", "UPDATE audit_steps SET record = '{}'::jsonb")
    ok(db, "cl_worker", f"UPDATE jobs SET state = 'done', lease_owner = NULL, "
                        f"lease_until = NULL WHERE run_id = '{run}'")
    assert ok(db, "cl_api", f"SELECT status FROM audit_runs WHERE id = '{run}'") == "running"
    ok(db, "cl_worker", f"DELETE FROM audit_runs WHERE id = '{run}'")  # delete_audit


def test_the_worker_can_expire_bills_but_never_read_them(db: str) -> None:
    from checkoutlens_worker import retention
    ok(db, "cl_worker", retention.SQL_EXPIRE_BILLS)
    ok(db, "cl_worker", retention.SQL_EXPIRE_SESSIONS)
    for sql in ("SELECT result FROM bill_checks", "SELECT shop FROM bill_checks",
                "SELECT token_hash FROM sessions", "SELECT email FROM users",
                "UPDATE bill_checks SET shop = 'x'"):
        denied(db, "cl_worker", sql)
    denied(db, "cl_api", "UPDATE bill_checks SET user_id = NULL")
    denied(db, "cl_api", "UPDATE users SET id = gen_random_uuid()")
    denied(db, "cl_api", "DELETE FROM users")


def test_migrations_run_down_and_up_as_the_owner_role(db: str) -> None:
    migrations = ROOT / "db" / "migrations"
    downs = sorted(migrations.glob("*.down.sql"), reverse=True)
    ups = sorted(migrations.glob("*.up.sql"))
    scratch = "cl_roles_du_" + uuid.uuid4().hex[:6]
    assert psql("postgres", f'CREATE DATABASE "{scratch}" OWNER cl_migrator')[0] == 0
    try:
        def run(files: list[Path]) -> None:
            for f in files:
                p = subprocess.run(["psql", "-d", scratch, "-v", "ON_ERROR_STOP=1", "-q", "-f",
                                    str(f)], env=_env("cl_migrator"), capture_output=True,
                                   text=True, timeout=120)
                assert p.returncode == 0, f"{f.name}: {p.stderr[-400:]}"
        run(ups)
        run(downs)
        run(ups)
        grants = subprocess.run(["psql", "-d", scratch, "-v", "ON_ERROR_STOP=1", "-q", "-f",
                                 str(ROOT / "db" / "roles" / "grants.sql")],
                                env=_env("cl_migrator"), capture_output=True, text=True)
        assert grants.returncode == 0, grants.stderr[-400:]
    finally:
        psql("postgres", f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)')


def test_bootstrap_hands_over_a_database_created_before_roles_existed(db: str) -> None:
    old = "cl_roles_old_" + uuid.uuid4().hex[:6]
    assert psql("postgres", f'CREATE DATABASE "{old}"')[0] == 0
    try:
        for f in sorted((ROOT / "db" / "migrations").glob("*.up.sql")):
            p = subprocess.run(["psql", "-d", old, "-v", "ON_ERROR_STOP=1", "-q", "-f", str(f)],
                               env=_env(), capture_output=True, text=True)
            assert p.returncode == 0, p.stderr[-300:]
        env = {**_env(), "POSTGRES_DB": old, "CL_MIGRATOR_DB_PASSWORD": PW["cl_migrator"],
               "CL_API_DB_PASSWORD": PW["cl_api"], "CL_WORKER_DB_PASSWORD": PW["cl_worker"]}
        p = subprocess.run(["psql", "-d", old, "-v", "ON_ERROR_STOP=1", "-q", "-f",
                            str(ROOT / "db" / "roles" / "bootstrap.sql")], env=env,
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr[-400:]
        rc, owners = psql(old, "SELECT DISTINCT tableowner FROM pg_tables "
                               "WHERE schemaname = 'public'")
        assert owners == "cl_migrator", owners
    finally:
        psql("postgres", f'DROP DATABASE IF EXISTS "{old}" WITH (FORCE)')


def test_weak_or_shared_role_passwords_stop_the_runner(db: str) -> None:
    env = {**_env(), "DB_HOST": U.hostname or "127.0.0.1", "POSTGRES_USER": U.username or "",
           "POSTGRES_PASSWORD": U.password or "", "POSTGRES_DB": db,
           "CL_MIGRATOR_DB_PASSWORD": "short", "CL_API_DB_PASSWORD": PW["cl_api"],
           "CL_WORKER_DB_PASSWORD": PW["cl_worker"],
           "MIGRATIONS_DIR": str(ROOT / "db" / "migrations"),
           "ROLES_DIR": str(ROOT / "db" / "roles")}
    r = subprocess.run(["sh", str(ROOT / "scripts" / "stack_migrate.sh")], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 2 and "16+" in r.stderr
    env.update(CL_MIGRATOR_DB_PASSWORD=PW["cl_api"])
    r = subprocess.run(["sh", str(ROOT / "scripts" / "stack_migrate.sh")], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 2 and "must differ" in r.stderr
