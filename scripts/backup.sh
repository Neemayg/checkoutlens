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
# The database is dumped first. pg_dump reads one consistent snapshot, and the manifest below is
# derived from the DUMP ITSELF, not from the live database, so a commit or a new audit between
# the two steps can never make a good backup look broken (review finding REL-06).
$COMPOSE exec -T db sh -c 'pg_dump -U cl_backup -Fc "$POSTGRES_DB"' > "$WORK/db.dump"
[ -s "$WORK/db.dump" ] || die "pg_dump produced nothing"
# tar exits 1 when a file changed while it was read (the worker is allowed to keep writing);
# anything above 1 is a real failure.
rc=0; $COMPOSE exec -T api tar -C /artefacts -cf - . > "$WORK/artefacts.tar" || rc=$?
[ "$rc" -le 1 ] || die "reading the artefacts failed (tar exit $rc)"
tar -tf "$WORK/artefacts.tar" | sed 's#^\./##' > "$WORK/tar_files.txt"
$COMPOSE exec -T db pg_restore --data-only -f - < "$WORK/db.dump" > "$WORK/data.sql"
python3 - "$WORK" "${TABLES[*]}" <<'PY'
import datetime, hashlib, json, re, sys
work, tables = sys.argv[1], sys.argv[2].split()
now = datetime.datetime.now(datetime.UTC)   # after the artefacts were read
copies: dict[str, tuple[list[str], list[list[str]]]] = {}
cur = None
for line in open(f"{work}/data.sql", encoding="utf-8"):
    line = line.rstrip("\n")
    m = re.match(r"COPY (?:public\.)?(\w+) \((.*)\) FROM stdin;", line)
    if m:
        cur = m.group(1); copies[cur] = ([c.strip() for c in m.group(2).split(",")], []); continue
    if cur is not None:
        if line == "\\.": cur = None
        else: copies[cur][1].append(line.split("\t"))
counts = {t: len(copies.get(t, ([], []))[1]) for t in tables}
migs = sorted(r[copies["cl_migrations_applied"][0].index("name")]
              for r in copies.get("cl_migrations_applied", ([], []))[1])
cols, rows = copies.get("artefacts", ([], []))
ip, ie = cols.index("path"), cols.index("expires_at")
files = set(open(f"{work}/tar_files.txt").read().split())
def due(text: str) -> bool:
    if text == "\\N": return False
    return datetime.datetime.fromisoformat(re.sub(r"([+-]\d\d)$", r"\1:00", text)) < now
expired, lost = [], []
for r in rows:
    if r[ip] in files: continue
    (expired if due(r[ie]) else lost).append(r[ip])
sha = lambda p: hashlib.sha256(open(f"{work}/{p}", "rb").read()).hexdigest()
json.dump({"format": 2, "created_utc": now.isoformat(), "table_counts": counts,
           "migrations": migs,
           # Rows whose file is gone and whose retention time had passed: retention did its job.
           "artefact_rows_expired_without_file": sorted(expired),
           # Rows whose file is gone although it should still exist: evidence that is lost.
           "artefact_rows_lost": sorted(lost),
           "sha256": {"db.dump": sha("db.dump"), "artefacts.tar": sha("artefacts.tar")}},
          open(f"{work}/manifest.json", "w"), indent=1)
print(f"manifest: {sum(counts.values())} rows, {len(expired)} expired file(s) absent, "
      f"{len(lost)} LOST file(s)", file=sys.stderr)
PY
rm -f "$WORK/data.sql"
LOST="$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["artefact_rows_lost"]))' "$WORK/manifest.json")"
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
# The backup is written either way (the database is worth keeping), but lost evidence must not
# pass silently: exit 3 so a scheduler or the operator sees it.
if [ "$LOST" != 0 ]; then
  echo "WARNING: $LOST artefact file(s) listed in the database are missing from the volume (not expired)." >&2
  echo "         The backup was written, but that evidence is lost. See docs/backup-recovery.md." >&2
  exit 3
fi
