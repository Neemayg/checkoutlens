# Database roles (change D)

The PostgreSQL superuser (`POSTGRES_PASSWORD`) is used only to create the roles, to create and drop
scratch databases during a restore, and by an operator. The application never connects with it.

| Role | Used by | Can do | Cannot do |
|---|---|---|---|
| `cl_migrator` | the migrate service, the operator (targets, eval) | Owns the database and every table; runs migrations and `db/roles/grants.sql` | Be a superuser, create roles or databases |
| `cl_api` | API | Read all result tables; insert `audit_runs`, `jobs`, `reviews`. Accounts and bills: read and insert `users`, `sessions`, `bill_checks`; delete `sessions` and `bill_checks`; update a person's profile columns and a bill's verdict columns | Update or delete any audit data; delete a person; change a saved bill's lines or total; write `targets`; read `cl_migrations_applied`; any DDL |
| `cl_worker` | worker | Claim and update `jobs`; read targets; insert and delete the per-run result tables; update `audit_runs`; delete expired `sessions` and `bill_checks`, of which it can read only `expires_at` | Read a bill, a session or anything in `users`; write `targets` or `reviews`; read `cl_migrations_applied`; any DDL |
| `cl_backup` | `scripts/backup.sh` | `pg_read_all_data` only; no password, local socket in the database container only | Write anything |

Files: `db/roles/bootstrap.sql` (superuser, idempotent), `db/roles/grants.sql` (as `cl_migrator`, after
migrations), `scripts/stack_migrate.sh` (runs both around the migrations). New tables must be added
to `grants.sql`; `tests/test_db_roles.py` fails if a table has no recorded decision.

Restore: `scripts/restore.sh` creates the scratch database owned by `cl_migrator` and restores with
`--role=cl_migrator`; `scripts/stack_backup_test.sh` checks that the restored database is owned by
`cl_migrator` and that each role keeps exactly its privileges.

Status: verified locally on PostgreSQL 16 (bootstrap, migrations, grants, idempotent re-run, allowed and
denied operations). Integrated-stack verification: see the CI result recorded in `claude/status-log.md`.
