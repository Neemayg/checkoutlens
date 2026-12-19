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

APP_OWNER="$($C exec -T api sh -c 'printf %s:%s "$(id -u)" "$(id -g)"')"
[[ "$APP_OWNER" =~ ^[0-9]+:[0-9]+$ ]] || fail "could not read the app user's uid:gid ($APP_OWNER)"
OUT="$(CL_ARTEFACT_OWNER="$APP_OWNER" bash scripts/restore.sh "$BK" cl_restore_test "$T/restored-artefacts" 2>&1)" \
  || { echo "$OUT" | tail -5; fail "restore into a new database failed"; }
echo "$OUT" | tail -4
echo "$OUT" | grep -q "RESTORE OK" || fail "restore did not report success"
echo "PASS restore: row counts, migrations and artefact hashes match"

# REL-10: the restored artefacts must be usable by the app's own user, not just by the operator.
echo "== restored artefacts are readable and writable by the app user =="
APP_IMAGE="$(docker inspect -f '{{.Image}}' "$($C ps -q api)")"
FIRST="$($C exec -T db sh -c 'psql -U "$POSTGRES_USER" -d cl_restore_test -qAt -c "SELECT path FROM artefacts ORDER BY path LIMIT 1"' | head -1)"
[ -n "$FIRST" ] || fail "the restored database lists no artefacts to read"
docker run --rm --network none --user "$APP_OWNER" --read-only --cap-drop ALL \
  -v "$T/restored-artefacts:/artefacts:ro" --entrypoint python3 "$APP_IMAGE" \
  -c 'import sys; open("/artefacts/" + sys.argv[1], "rb").read(16)' "$FIRST" \
  || fail "the app user cannot read the restored artefact $FIRST"
docker run --rm --network none --user "$APP_OWNER" --read-only --cap-drop ALL \
  -v "$T/restored-artefacts:/artefacts" --entrypoint python3 "$APP_IMAGE" \
  -c 'import os; os.makedirs("/artefacts/_write_probe/a1"); os.rmdir("/artefacts/_write_probe/a1"); os.rmdir("/artefacts/_write_probe")' \
  || fail "the app user cannot create run directories in the restored artefacts"
echo "PASS the restored artefacts are readable and writable by the app user"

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

# REL-06: a missing sidecar checksum is refused, and a backup is consistent while audits write.
mkdir -p "$T/nosum" && cp "$BK" "$T/nosum/b.tar.gpg"
bash scripts/restore.sh "$T/nosum/b.tar.gpg" cl_restore_bad3 "$T/bad3" >/dev/null 2>&1 \
  && fail "restore accepted a backup with no .sha256 next to it"
echo "PASS a backup without its checksum file is refused"
QA=$(queue_audit smoke-backup-live) || fail "queue an audit to run during a backup"
await_running "$QA"
BK2="$(bash scripts/backup.sh "$T/backups2" | tail -1)" || fail "a backup taken while an audit runs failed"
CL_ARTEFACT_OWNER="$APP_OWNER" bash scripts/restore.sh "$BK2" cl_restore_live "$T/live-artefacts" >/dev/null 2>&1 \
  || fail "a backup taken while an audit was running did not restore"
echo "PASS a backup taken while an audit was running restores cleanly"
[ "$(wait_status "$QA")" = succeeded ] || fail "the audit that ran during the backup did not finish"

# REL-06: evidence that vanished before its time is reported, never relabelled as expired.
GONE="$($C exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -qAt -c "SELECT path FROM artefacts WHERE expires_at > now() ORDER BY path LIMIT 1"' | head -1)"
[ -n "$GONE" ] || fail "no unexpired artefact to remove for the loss test"
$C exec -T worker rm -f "/artefacts/$GONE" || fail "could not remove the artefact file"
rc=0; BK3="$(bash scripts/backup.sh "$T/backups3" 2>/dev/null | tail -1)" || rc=$?
[ "$rc" = 3 ] || fail "a backup with lost evidence should exit 3, got $rc"
[ -s "$BK3" ] || fail "the backup with lost evidence was not written"
bash scripts/restore.sh "$BK3" cl_restore_loss "$T/loss1" >/dev/null 2>&1 \
  && fail "restore reported OK although evidence was lost"
CL_RESTORE_ACCEPT_LOSS=1 bash scripts/restore.sh "$BK3" cl_restore_loss2 "$T/loss2" >/dev/null 2>&1 \
  || fail "restore refused even though the operator accepted the loss"
echo "PASS lost evidence: the backup exits 3, restore fails unless the loss is accepted explicitly"

$C exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS cl_restore_test" -c "DROP DATABASE IF EXISTS cl_restore_bad" -c "DROP DATABASE IF EXISTS cl_restore_bad2" -c "DROP DATABASE IF EXISTS cl_restore_bad3" -c "DROP DATABASE IF EXISTS cl_restore_live" -c "DROP DATABASE IF EXISTS cl_restore_loss" -c "DROP DATABASE IF EXISTS cl_restore_loss2"' >/dev/null
rm -rf "$T"
