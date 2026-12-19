#!/bin/sh
# Apply db/migrations/*.up.sql in order, once each. Runs inside the postgres image as
# the one-shot `migrate` service of docker-compose.stack.yml. Safe to run again.
# Each migration and its record in cl_migrations_applied commit in ONE transaction, under an
# advisory lock, so a crash cannot leave a migration applied but unrecorded (review REL-04).
set -eu
DB_HOST="${DB_HOST:-db}"; MIGRATIONS_DIR="${MIGRATIONS_DIR:-/migrations}"; ROLES_DIR="${ROLES_DIR:-/roles}"
# Roles (change D). The superuser is used for the role bootstrap only; the migrations and the
# grants run as cl_migrator, the owner of the schema. See db/roles/.
for v in CL_MIGRATOR_DB_PASSWORD CL_API_DB_PASSWORD CL_WORKER_DB_PASSWORD; do
  eval "val=\${$v:-}"
  [ "${#val}" -ge 16 ] || { echo "$v must be set (16+ characters)" >&2; exit 2; }
done
[ "$CL_MIGRATOR_DB_PASSWORD" != "$CL_API_DB_PASSWORD" ] && [ "$CL_API_DB_PASSWORD" != "$CL_WORKER_DB_PASSWORD" ] \
  && [ "$CL_MIGRATOR_DB_PASSWORD" != "$CL_WORKER_DB_PASSWORD" ] \
  || { echo "the three database role passwords must differ" >&2; exit 2; }
echo "database roles: bootstrap (superuser)"
PGPASSWORD="$POSTGRES_PASSWORD" psql -h "$DB_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q \
  -f "$ROLES_DIR/bootstrap.sql"
export PGPASSWORD="$CL_MIGRATOR_DB_PASSWORD"
psql_() { psql -h "$DB_HOST" -U cl_migrator -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q "$@"; }
psql_ -c "CREATE TABLE IF NOT EXISTS cl_migrations_applied (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
for f in $(ls "$MIGRATIONS_DIR"/*.up.sql | sort); do
  name=$(basename "$f" .up.sql)
  case "$name" in
    [0-9][0-9][0-9][0-9]_*) ;;
    *) echo "refusing unexpected migration name: $name" >&2; exit 2 ;;
  esac
  if printf '%s' "$name" | grep -q '[^a-z0-9_]'; then
    echo "refusing unexpected migration name: $name" >&2; exit 2
  fi
  done_=$(psql_ -tA -c "SELECT count(*) FROM cl_migrations_applied WHERE name = '$name'")
  if [ "$done_" != "0" ]; then
    echo "already applied: $name"; continue
  fi
  echo "applying $name"
  # The files carry their own BEGIN;/COMMIT; lines (so they also run alone with psql -f);
  # here they are stripped and the whole step runs as one transaction with the record.
  {
    echo "BEGIN;"
    echo "SELECT pg_advisory_xact_lock(814220);"
    sed -e '/^BEGIN;[[:space:]]*$/d' -e '/^COMMIT;[[:space:]]*$/d' "$f"
    echo "INSERT INTO cl_migrations_applied (name) VALUES ('$name');"
    echo "COMMIT;"
  } | psql_
done
echo "database roles: grants (cl_migrator)"
psql_ -f "$ROLES_DIR/grants.sql"
echo "migrations up to date"
