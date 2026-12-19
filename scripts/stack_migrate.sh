#!/bin/sh
# Apply db/migrations/*.up.sql in order, once each. Runs inside the postgres image as
# the one-shot `migrate` service of docker-compose.stack.yml. Safe to run again.
# Each migration and its record in cl_migrations_applied commit in ONE transaction, under an
# advisory lock, so a crash cannot leave a migration applied but unrecorded (review REL-04).
set -eu
export PGPASSWORD="$POSTGRES_PASSWORD"
psql_() { psql -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q "$@"; }
psql_ -c "CREATE TABLE IF NOT EXISTS cl_migrations_applied (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
for f in $(ls /migrations/*.up.sql | sort); do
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
echo "migrations up to date"
