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

echo "== restored database: ownership and role privileges (change D) =="
role_sql() {  # $1 role, $2 SQL; echoes "ok" or "denied"
  if $C exec -T db sh -c 'psql -U "$1" -d cl_restore_test -v ON_ERROR_STOP=1 -qAt -c "$2"' sh "$1" "$2" >/dev/null 2>&1; then echo ok; else echo denied; fi
}
OWNERS=$($C exec -T db sh -c 'psql -U "$POSTGRES_USER" -d cl_restore_test -qAt -c "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = '"'"'public'"'"'"')
[ "$OWNERS" = "cl_migrator" ] || fail "restored tables are owned by: $OWNERS (expected cl_migrator)"
[ "$(role_sql cl_api 'SELECT count(*) FROM audit_runs')" = ok ] || fail "cl_api cannot read the restored database"
[ "$(role_sql cl_worker 'SELECT count(*) FROM jobs')" = ok ] || fail "cl_worker cannot read the restored database"
[ "$(role_sql cl_backup 'SELECT count(*) FROM findings')" = ok ] || fail "cl_backup cannot read the restored database"
[ "$(role_sql cl_api "INSERT INTO targets (id, name, kind, base_url) VALUES ('x','x','patternlab','http://x')")" = denied ] || fail "cl_api can write targets after restore"
[ "$(role_sql cl_worker 'DELETE FROM reviews')" = denied ] || fail "cl_worker can touch reviews after restore"
[ "$(role_sql cl_backup 'DELETE FROM jobs')" = denied ] || fail "cl_backup can write after restore"
[ "$(role_sql cl_migrator 'SELECT 1 FROM cl_migrations_applied LIMIT 1')" = ok ] || fail "owner cannot read migration history"
echo "PASS restored database: owned by cl_migrator; roles keep exactly their privileges"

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
