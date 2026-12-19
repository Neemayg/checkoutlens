#!/usr/bin/env bash
# Restore a backup into a NEW database and a NEW artefacts directory, then verify it.
#   CL_BACKUP_PASSPHRASE_FILE=... bash scripts/restore.sh <backup.tar.gpg> <new-db-name> <new-artefacts-dir>
# It never overwrites the live database. To recover for real: restore into a new name, check
# the report, then point DATABASE_URL (and the artefacts volume) at the restored copies.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/backup_lib.sh
source scripts/backup_lib.sh
FILE="${1:?backup file}"; NEWDB="${2:?new database name}"; ADIR="${3:?new artefacts directory}"
PASS="${CL_BACKUP_PASSPHRASE_FILE:?set CL_BACKUP_PASSPHRASE_FILE}"
[[ "$NEWDB" =~ ^[a-z][a-z0-9_]{2,40}$ ]] || die "database name must be lowercase letters, digits, underscore"
LIVE="$($COMPOSE exec -T db sh -c 'printf %s "$POSTGRES_DB"')"
[ "$NEWDB" != "$LIVE" ] || die "refusing to restore over the live database ($LIVE)"
[ ! -e "$ADIR" ] || [ -z "$(ls -A "$ADIR")" ] || die "artefacts directory must be new or empty"
if [ -f "$FILE.sha256" ]; then
  (cd "$(dirname "$FILE")" && sha256sum -c --quiet "$(basename "$FILE").sha256") \
    || die "the encrypted file does not match its checksum (damaged or tampered)"
fi
umask 077
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASS" --decrypt "$FILE" \
  | tar -C "$WORK" -xf - || die "decryption failed (wrong passphrase, or the file is damaged)"
python3 - "$WORK" <<'PY' || die "manifest check failed: the contents do not match what was backed up"
import hashlib, json, sys
w = sys.argv[1]; m = json.load(open(f"{w}/manifest.json"))
for name, want in m["sha256"].items():
    assert hashlib.sha256(open(f"{w}/{name}", "rb").read()).hexdigest() == want, name
PY
mkdir -p "$ADIR"; tar -C "$ADIR" -xf "$WORK/artefacts.tar"
$COMPOSE exec -T db sh -c 'createdb -U "$POSTGRES_USER" -O cl_migrator "$0"' "$NEWDB"
$COMPOSE exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$0" --no-owner --role=cl_migrator --exit-on-error' "$NEWDB" < "$WORK/db.dump" \
  || { $COMPOSE exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$0"' "$NEWDB"; die "pg_restore failed; scratch database removed"; }

# Verify: same migrations, same row counts, every artefact file present with the recorded hash.
python3 - "$WORK/manifest.json" "$(table_counts "$NEWDB")" "$(migrations "$NEWDB")" <<'PY' || die "restore verification failed"
import json, sys
m = json.load(open(sys.argv[1])); counts = json.loads(sys.argv[2])
assert counts == m["table_counts"], f"row counts differ: restored {counts} vs backed up {m['table_counts']}"
assert sys.argv[3].split(",") == m["migrations"], "migration list differs"
print("restored row counts and migrations match the backup")
PY
echo "SELECT path || ' ' || sha256 FROM artefacts;" | psql_db "$NEWDB" | python3 -c '
import hashlib, json, os, sys
root, manifest = sys.argv[1], json.load(open(sys.argv[2]))
absent = set(manifest["artefact_rows_without_file"]); bad = 0; n = 0
for line in sys.stdin.read().splitlines():
    path, want = line.rsplit(" ", 1)
    if path in absent:
        continue            # the file was already gone when the backup was taken
    n += 1; p = os.path.join(root, path)
    if not os.path.isfile(p) or hashlib.sha256(open(p, "rb").read()).hexdigest() != want:
        bad += 1; print("artefact mismatch:", path, file=sys.stderr)
print(f"{n} artefact file(s) checked, {bad} mismatch(es), {len(absent)} already absent at backup time")
sys.exit(1 if bad else 0)' "$ADIR" "$WORK/manifest.json" || die "artefact files do not match the recorded hashes"
echo "RESTORE OK: database '$NEWDB', artefacts in '$ADIR'"
