# Backup and restore round trip against the running stack (sourced by stack_smoke.sh after the
# audit has produced real rows and evidence). Uses a throwaway passphrase and directories.
T="$(mktemp -d)"
PASSF="$T/pass"; head -c 48 /dev/urandom | base64 -w0 > "$PASSF"; chmod 600 "$PASSF"
export CL_BACKUP_PASSPHRASE_FILE="$PASSF" CL_COMPOSE="$C"
echo "== backup and restore =="
BK="$(bash scripts/backup.sh "$T/backups" | tail -1)"
[ -s "$BK" ] || fail "no backup file was produced"
echo "PASS encrypted backup written"
tar -tf "$BK" >/dev/null 2>&1 && fail "the backup is a readable tar, so it is not encrypted"
grep -q "PGDMP" "$BK" && fail "the backup contains a plaintext database dump"
echo "PASS the backup file is not readable without the passphrase"

OUT="$(bash scripts/restore.sh "$BK" cl_restore_test "$T/restored-artefacts" 2>&1)" \
  || { echo "$OUT" | tail -5; fail "restore into a new database failed"; }
echo "$OUT" | tail -4
echo "$OUT" | grep -q "RESTORE OK" || fail "restore did not report success"
echo "PASS restore: row counts, migrations and artefact hashes match"

LIVE="$($C exec -T db sh -c 'printf %s "$POSTGRES_DB"')"
bash scripts/restore.sh "$BK" "$LIVE" "$T/nope" >/dev/null 2>&1 && fail "restore agreed to overwrite the live database"
echo "PASS restore refuses to overwrite the live database"

printf 'wrong passphrase wrong passphrase' > "$T/wrong"
CL_BACKUP_PASSPHRASE_FILE="$T/wrong" bash scripts/restore.sh "$BK" cl_restore_bad "$T/bad1" >/dev/null 2>&1 \
  && fail "restore accepted a wrong passphrase"
echo "PASS a wrong passphrase is refused"

cp "$BK" "$T/tampered.tar.gpg"
python3 - "$T/tampered.tar.gpg" <<'PY'
import sys
p = sys.argv[1]; b = bytearray(open(p, "rb").read()); b[len(b) // 2] ^= 0xFF; open(p, "wb").write(b)
PY
bash scripts/restore.sh "$T/tampered.tar.gpg" cl_restore_bad2 "$T/bad2" >/dev/null 2>&1 \
  && fail "restore accepted a damaged backup"
echo "PASS a damaged backup is refused"
$C exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS cl_restore_test" -c "DROP DATABASE IF EXISTS cl_restore_bad" -c "DROP DATABASE IF EXISTS cl_restore_bad2"' >/dev/null
rm -rf "$T"
