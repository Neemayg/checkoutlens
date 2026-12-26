#!/usr/bin/env bash
# Starts the deployment overlay for real, but for this machine only: the public name is
# `localhost`, so Caddy signs its own certificate, and ports 80 and 443 are bound to 127.0.0.1.
# Checks what no other test can: TLS, the real proxy chain, the address throttling sees, the logs
# and the API's one way out. Needs Docker. Throwaway secrets; wiped at the end.
#   bash scripts/edge_smoke.sh
set -euo pipefail
cd "$(dirname "$0")/.."
# Its own Compose project: this script wipes its storage at the end, and the demo's must survive.
export COMPOSE_PROJECT_NAME=checkoutlens-edge
random() { LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 48 || true; }
for v in POSTGRES_PASSWORD CL_MIGRATOR_DB_PASSWORD CL_API_DB_PASSWORD CL_WORKER_DB_PASSWORD \
         CL_BROWSER_TOKEN CL_ADMIN_TOKEN; do export "$v=$(random)"; done
export CL_EDGE_HOST=localhost
export CL_GOOGLE_CLIENT_ID="" CL_GOOGLE_CLIENT_SECRET="" CL_ADMIN_EMAILS="" CL_ALLOWED_EMAILS=""
TMP="$(mktemp -d)"
printf 'services:\n  edge:\n    ports: !override ["127.0.0.1:80:80", "127.0.0.1:443:443"]\n' > "$TMP/local.yml"
C="docker compose --project-directory . -f docker-compose.yml -f docker-compose.stack.yml -f deploy/docker-compose.prod.yml -f $TMP/local.yml --profile stack --profile edge"
fail() {
  echo "FAIL $*"; $C ps -a || true
  why="$($C logs --no-log-prefix --tail 12 edge api signin-proxy 2>&1 | tail -30 || true)"; echo "$why"
  echo "::error title=edge smoke::$(printf '%s %s' "$*" "$why" | tr '\n' ' ' | cut -c1-1400)"; exit 1
}
trap '$C down -v --remove-orphans >/dev/null 2>&1 || true; rm -rf "$TMP"' EXIT

$C up -d --build --wait > "$TMP/up.log" 2>&1 || { tail -30 "$TMP/up.log"; fail "did not start: $(tail -4 "$TMP/up.log")"; }
$C exec -T edge cat /data/caddy/pki/authorities/local/root.crt > "$TMP/ca.crt" || fail "no local certificate"
WEB=https://localhost
web() { curl -sS --max-time 20 --cacert "$TMP/ca.crt" "$@"; }

echo "== TLS and headers =="
[ "$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' http://localhost/ui/)" = "308 https://localhost/ui/" ] || fail "http is not sent to https"
web -D "$TMP/headers" -o /dev/null "$WEB/ui/" || fail "the certificate did not verify"
for h in strict-transport-security content-security-policy permissions-policy cross-origin-opener-policy; do
  grep -qi "^$h:" "$TMP/headers" || fail "header missing: $h"; done
if grep -qi '^server:' "$TMP/headers"; then fail "the server names its software"; fi
if curl -s -o /dev/null --max-time 3 http://127.0.0.1:8080/healthz; then fail "the API answers without the edge"; fi
echo "PASS https only, certificate checked, headers present, API not published"

echo "== sign in through the edge =="
printf '{"key":"%s"}' "$CL_ADMIN_TOKEN" > "$TMP/key.json"
web -D "$TMP/signin" -o /dev/null -H 'Content-Type: application/json' -d "@$TMP/key.json" "$WEB/v1/session"
grep -i '^set-cookie:' "$TMP/signin" | grep -i secure | grep -i httponly | grep -qi 'samesite=strict' || fail "session cookie flags"
COOKIE="$(sed -n 's/^[Ss]et-[Cc]ookie: \(cl_session=[^;]*\).*/\1/p' "$TMP/signin")"
[ "$(web -o /dev/null -w '%{http_code}' -H "Cookie: $COOKIE" "$WEB/v1/bills")" = 200 ] || fail "the session does not work"
code() { web -o /dev/null -w '%{http_code}' -X DELETE -H "Cookie: $COOKIE" "$@" "$WEB/v1/bills"; }
[ "$(code -H 'X-CL-Request: 1' -H 'Origin: https://evil.example')" = 403 ] || fail "a foreign page could make a change"
[ "$(code -H 'X-CL-Request: 1' -H 'Origin: https://localhost')" = 200 ] || fail "our own page could not make a change"
echo "PASS Secure cookie, session, foreign origin refused"

echo "== limits =="
head -c 1500000 /dev/zero | tr '\0' 'a' > "$TMP/big"
got="$(web -o /dev/null -w '%{http_code}' -H "Cookie: $COOKIE" -H 'X-CL-Request: 1' -H 'Content-Type: application/json' --data-binary "@$TMP/big" "$WEB/v1/bills/read" || true)"
[ "$got" = 413 ] || fail "a 1.5 MB request got $got, not 413"
last=""
for i in $(seq 1 21); do   # a made-up X-Forwarded-For each time must not look like a new visitor
  last="$(web -o /dev/null -w '%{http_code}' -H "X-Forwarded-For: 203.0.113.$i" -H 'Authorization: Bearer wrong' "$WEB/v1/audits")"; done
[ "$last" = 429 ] || fail "guessing the key was not slowed down (last answer $last)"
echo "PASS large requests refused, key guessing slowed down despite forged addresses"

echo "== the API's one way out =="
$C exec -T api python3 - <<'PY' || fail "the API's way out"
import socket, urllib.error, urllib.request
for host in ("1.1.1.1", "oauth2.googleapis.com"):
    try:
        socket.create_connection((host, 443), timeout=4).close()
    except OSError:
        continue
    raise SystemExit(f"the API reached {host} directly")
web = urllib.request.build_opener(urllib.request.ProxyHandler({"https": "http://signin-proxy:4750"}))
def ask(url):
    try:
        return web.open(urllib.request.Request(url, data=b"grant_type=none"), timeout=15).status
    except urllib.error.HTTPError as e:
        return e.code          # the far server answered: the tunnel worked
    except OSError as e:
        return str(e)          # the proxy refused the tunnel
google = ask("https://oauth2.googleapis.com/token")
assert google in (400, 401), f"Google's token address did not answer: {google}"
for url in ("https://example.com/", "https://www.googleapis.com/", "https://db:5432/", "https://169.254.169.254/"):
    got = ask(url)
    assert isinstance(got, str), f"{url} was reachable: {got}"
print("PASS only Google's token address, only through the proxy")
PY

echo "== nothing private in the logs =="
web -o /dev/null -H "Authorization: Bearer $CL_ADMIN_TOKEN" "$WEB/auth/google/callback?code=PRIVATECODE&state=PRIVATESTATE"
sleep 2
$C logs --no-log-prefix edge api signin-proxy > "$TMP/logs" 2>&1
grep -q '/auth/google/callback' "$TMP/logs" || fail "the edge logged nothing, so this check proves nothing"
for secret in "$CL_ADMIN_TOKEN" "${COOKIE#*=}" PRIVATECODE PRIVATESTATE; do
  if grep -qF "$secret" "$TMP/logs"; then fail "a secret reached the logs"; fi; done
echo "PASS no key, session or sign-in code in the logs"
echo "PASS edge smoke test"
