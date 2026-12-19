#!/usr/bin/env bash
# Encrypted backup of the database and the evidence artefacts.
#   CL_BACKUP_PASSPHRASE_FILE=/secure/path/passphrase bash scripts/backup.sh [output-dir]
# Output: <dir>/cl-backup-<UTC>.tar.gpg and a .sha256 next to it (mode 600).
# The archive holds db.dump (pg_dump custom format), artefacts.tar and manifest.json; the whole
# thing is encrypted with GnuPG symmetric AES-256. Keep the passphrase somewhere other than
# the backups, or the encryption protects nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/backup_lib.sh
source scripts/backup_lib.sh
OUT="${1:-backups}"
PASS="${CL_BACKUP_PASSPHRASE_FILE:?set CL_BACKUP_PASSPHRASE_FILE to a file holding the passphrase}"
[ -s "$PASS" ] || die "passphrase file is empty or missing"
[ "$(wc -c <"$PASS")" -ge 20 ] || die "passphrase must be at least 20 characters"
umask 077
mkdir -p "$OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

DBNAME="$($COMPOSE exec -T db sh -c 'printf %s "$POSTGRES_DB"')"
$COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$WORK/db.dump"
$COMPOSE exec -T api tar -C /artefacts -cf - . > "$WORK/artefacts.tar"
[ -s "$WORK/db.dump" ] || die "pg_dump produced nothing"

echo "SELECT path FROM artefacts;" | psql_db "$DBNAME" > "$WORK/artefact_paths.txt"
tar -tf "$WORK/artefacts.tar" | sed 's#^\./##' > "$WORK/tar_files.txt"
python3 - "$WORK" "$(table_counts "$DBNAME")" "$(migrations "$DBNAME")" <<'PY'
import hashlib, json, sys, datetime
work, counts, migs = sys.argv[1], json.loads(sys.argv[2]), sys.argv[3]
rows = set(open(f"{work}/artefact_paths.txt").read().split())
files = set(open(f"{work}/tar_files.txt").read().split())
missing = sorted(rows - files)   # rows whose file was already gone at backup time (expired)
sha = lambda p: hashlib.sha256(open(f"{work}/{p}", "rb").read()).hexdigest()
json.dump({"format": 1, "created_utc": datetime.datetime.now(datetime.UTC).isoformat(),
           "table_counts": counts, "migrations": migs.split(","),
           "artefact_rows_without_file": missing,
           "sha256": {"db.dump": sha("db.dump"), "artefacts.tar": sha("artefacts.tar")}},
          open(f"{work}/manifest.json", "w"), indent=1)
PY
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="$OUT/cl-backup-$STAMP.tar.gpg"
# Written under a temporary name and moved into place only when complete, with its checksum
# written first: an interrupted run never leaves a file that looks like a finished backup.
PART="$FILE.partial"
trap 'rm -rf "$WORK" "$PART" "$PART.sha256"' EXIT
tar -C "$WORK" -cf - db.dump artefacts.tar manifest.json \
  | gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASS" \
        --symmetric --cipher-algo AES256 --compress-algo none -o "$PART"
sync "$PART" 2>/dev/null || sync
SUM="$(sha256sum "$PART" | cut -d' ' -f1)"
printf '%s  %s\n' "$SUM" "$(basename "$FILE")" > "$PART.sha256"
chmod 600 "$PART" "$PART.sha256"
mv "$PART.sha256" "$FILE.sha256"
mv "$PART" "$FILE"
echo "$FILE"
