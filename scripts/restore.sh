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
elif [ "${CL_RESTORE_WITHOUT_SIDECAR:-}" != 1 ]; then
  die "no $FILE.sha256 next to the backup; copy it with the backup (or set CL_RESTORE_WITHOUT_SIDECAR=1 if you accept that the file is not checked against it)"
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
# The API and worker run as the container user (pwuser), not as whoever runs this script. Without
# this the restored evidence is unreadable and the worker cannot create run directories
# (review finding REL-10). CL_ARTEFACT_OWNER is "uid:gid" of that user; see docs/backup-recovery.md.
if [ -n "${CL_ARTEFACT_OWNER:-}" ]; then
  [[ "$CL_ARTEFACT_OWNER" =~ ^[0-9]+:[0-9]+$ ]] || die "CL_ARTEFACT_OWNER must look like 1001:1001"
  if [ "$(id -u)" = 0 ]; then chown -R "$CL_ARTEFACT_OWNER" "$ADIR"; else sudo chown -R "$CL_ARTEFACT_OWNER" "$ADIR"; fi
else
  echo "NOTE: CL_ARTEFACT_OWNER is not set: the restored files belong to $(id -un). The services run as a" >&2
  echo "      different user and will not be able to read them until you chown -R them (docs/backup-recovery.md)." >&2
fi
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
absent = set(manifest["artefact_rows_expired_without_file"]); bad = 0; n = 0
lost = set(manifest["artefact_rows_lost"])
accept = os.environ.get("CL_RESTORE_ACCEPT_LOSS") == "1"
for line in sys.stdin.read().splitlines():
    path, want = line.rsplit(" ", 1)
    if path in absent:
        continue            # retention had already removed it, on schedule
    if path in lost and accept:
        continue            # the backup said this evidence was already lost; the operator accepted that
    n += 1; p = os.path.join(root, path)
    if not os.path.isfile(p) or hashlib.sha256(open(p, "rb").read()).hexdigest() != want:
        bad += 1; print("artefact mismatch:", path, file=sys.stderr)
note = " (accepted)" if lost and accept else ""
print(f"{n} artefact file(s) checked, {bad} mismatch(es), {len(absent)} expired and absent, "
      f"{len(lost)} recorded as lost{note}")
sys.exit(1 if bad else 0)' "$ADIR" "$WORK/manifest.json" || die "artefact files do not match the recorded hashes"
echo "RESTORE OK: database '$NEWDB', artefacts in '$ADIR'"
