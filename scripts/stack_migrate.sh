#!/bin/sh
# Apply db/migrations/*.up.sql in order, once each. Runs inside the postgres image as
# the one-shot `migrate` service of docker-compose.stack.yml. Safe to run again.
set -eu
export PGPASSWORD="$POSTGRES_PASSWORD"
psql_() { psql -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q "$@"; }
psql_ -c "CREATE TABLE IF NOT EXISTS cl_migrations_applied (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
for f in $(ls /migrations/*.up.sql | sort); do
  name=$(basename "$f" .up.sql)
  done_=$(psql_ -tA -c "SELECT count(*) FROM cl_migrations_applied WHERE name = '$name'")
  if [ "$done_" = "0" ]; then
    echo "applying $name"
    psql_ -f "$f"
    psql_ -c "INSERT INTO cl_migrations_applied (name) VALUES ('$name')"
  else
    echo "already applied: $name"
  fi
done
echo "migrations up to date"
