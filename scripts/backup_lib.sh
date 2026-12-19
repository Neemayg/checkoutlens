# Shared helpers for backup.sh, restore.sh and the restore test. Source, don't run.
# COMPOSE selects the stack (default: the local one; a deployment adds its overlay).
COMPOSE="${CL_COMPOSE:-docker compose -f docker-compose.yml -f docker-compose.stack.yml --profile stack}"
TABLES=(targets audit_runs jobs audit_steps device_runs artefacts findings evidence reviews eval_runs guard_events)

die() { echo "ERROR: $*" >&2; exit 1; }

# Backups and their verification read through cl_backup (pg_read_all_data, no write rights, no
# password: it exists only on the database container's local socket). Only creating and dropping
# the scratch database during a restore uses the superuser (change D).
psql_db() {  # $1 database; $2 role (default cl_backup); stdin = SQL.
  $COMPOSE exec -T db sh -c 'psql -U "$1" -d "$0" -v ON_ERROR_STOP=1 -At' "$1" "${2:-cl_backup}"
}

table_counts() {  # $1 database -> JSON {table: rows}
  local sql="" t first=1
  for t in "${TABLES[@]}"; do
    [ $first = 1 ] || sql="$sql UNION ALL "; first=0
    sql="$sql SELECT '$t', count(*) FROM $t"
  done
  echo "$sql;" | psql_db "$1" | python3 -c '
import json, sys
print(json.dumps({l.split("|")[0]: int(l.split("|")[1]) for l in sys.stdin.read().split() if "|" in l}, sort_keys=True))'
}

migrations() {  # $1 database -> comma list of applied migration names
  echo "SELECT string_agg(name, ',' ORDER BY name) FROM cl_migrations_applied;" | psql_db "$1"
}

sha() { sha256sum "$1" | cut -d' ' -f1; }
