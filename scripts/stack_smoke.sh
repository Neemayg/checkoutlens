#!/usr/bin/env bash
# Stack smoke test: bring the whole local stack up and run one PatternLab audit through
# the real path (API -> queue -> worker -> browser -> egress proxy -> PatternLab ->
# detectors -> report). Needs Docker. Uses throwaway secrets; nothing leaves the machine.
#   bash scripts/stack_smoke.sh
set -euo pipefail
# Its own Compose project: this script wipes its storage at the end, and the demo's must survive.
export COMPOSE_PROJECT_NAME=checkoutlens-smoke
API=http://127.0.0.1:8080
if curl -s -o /dev/null --max-time 3 "$API"; then
  echo "Something already answers on $API, probably the demo. Stop it first (its audits are kept):"
  echo "  bash scripts/demo.sh stop"
  exit 1
fi

export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 24)}"
for v in CL_MIGRATOR_DB_PASSWORD CL_API_DB_PASSWORD CL_WORKER_DB_PASSWORD; do
  export "$v=${!v:-$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 32)}"
done
export CL_BROWSER_TOKEN="${CL_BROWSER_TOKEN:-$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 48)}"
export CL_ADMIN_TOKEN="${CL_ADMIN_TOKEN:-$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 48)}"
# Key sign-in is tested below, so a developer's own .env must not switch Google sign-in on here.
export CL_GOOGLE_CLIENT_ID="" CL_GOOGLE_CLIENT_SECRET="" CL_ADMIN_EMAILS="" CL_ALLOWED_EMAILS=""
export CL_PUBLIC_URL="$API"
# Targets are operator-managed: seeding one uses the owner role, not the worker's (change D).
OWNER_DSN="$(printf 'postgresql://%s:%s@db:5432/%s' cl_migrator "$CL_MIGRATOR_DB_PASSWORD" "${POSTGRES_DB:-checkoutlens}")"
C="docker compose -f docker-compose.yml -f docker-compose.stack.yml --profile stack"
AUTH="Authorization: Bearer $CL_ADMIN_TOKEN"
note() { echo "::error title=stack smoke::$(printf '%s' "$*" | tr '\n' ' ' | cut -c1-1400)"; }
fail() {
  echo "FAIL $*"
  $C ps -a 2>&1 | tail -12 || true
  $C logs --tail 40 worker api migrate proxy 2>&1 | tail -80 > /tmp/stack-logs.txt || true
  tail -60 /tmp/stack-logs.txt
  note "FAIL $*"
  note "worker: $($C logs --no-log-prefix --tail 25 worker 2>&1 | tail -25)"
  note "api: $($C logs --no-log-prefix --tail 8 api 2>&1 | tail -8)"
  exit 1
}
cleanup() { $C down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT
trap 'note "unexpected exit at line $LINENO: $BASH_COMMAND"' ERR

echo "== compose config validates =="
$C config --quiet && echo "PASS compose config"

echo "== build and start =="
$C up -d --build --wait > /tmp/stack-up.log 2>&1 || { tail -30 /tmp/stack-up.log; note "up: $(tail -8 /tmp/stack-up.log)"; fail "stack did not start"; }

echo "== register the PatternLab target =="
$C exec -T -e DATABASE_URL="$OWNER_DSN" \
  worker python3 /repo/scripts/seed_patternlab_target.py http://patternlab:3000 \
  || fail "seed target"

echo "== API basics =="
[ "$(curl -s -o /dev/null -w '%{http_code}' $API/healthz)" = 200 ] || fail "healthz"
[ "$(curl -s -o /dev/null -w '%{http_code}' $API/v1/audits)" = 401 ] || fail "no-token request was not refused"
HDRS=$(curl -s -D - -o /dev/null $API/ui/ || true)
printf '%s' "$HDRS" | grep -qi '^content-security-policy:' || fail "dashboard CSP header (got: $(printf '%s' "$HDRS" | head -3))"
echo "PASS healthz, token required, dashboard served with its CSP"

echo "== a URL in an audit request is refused =="
code=$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: smoke-url-refused' -X POST $API/v1/audits \
  -d '{"target_id":"tgt_patternlab","scenario_id":"sc-000000","url":"https://example.com"}')
[ "$code" = 422 ] || fail "URL field accepted (HTTP $code)"
echo "PASS unknown field (url) refused"

echo "== sign in with the setup key, save a bill, sign out =="
# The API runs as cl_api here, so every account and bill statement needs its real grant.
python3 - "$API" <<'PY' || fail "sign-in and saved bill"
import json, os, sys
import urllib.error, urllib.request
api, cookie = sys.argv[1], ""
def call(method, path, body=None):
    # X-CL-Request is what our own page sends; without it a signed-in change is refused.
    req = urllib.request.Request(api + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-CL-Request": "1", "Cookie": cookie})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r), r.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as e:
        return e.code, {}, ""
def want(status, *a):
    got = call(*a)
    assert got[0] == status, f"{a[0]} {a[1]}: HTTP {got[0]}, expected {status}"
    return got
want(401, "POST", "/v1/session", {"key": "not-the-key"})
want(401, "GET", "/v1/bills")
_, _, set_cookie = want(200, "POST", "/v1/session", {"key": os.environ["CL_ADMIN_TOKEN"]})
assert "HttpOnly" in set_cookie and "samesite=strict" in set_cookie.lower(), "session cookie flags"
cookie = set_cookie.split(";")[0]
me = want(200, "GET", "/v1/me")[1]
assert me["sign_in"] == "key" and me["user"]["admin"], me
text = "Notebook set\n₹199.00\nDelivery ₹40\nHandling fee ₹49\nOrder total ₹288"
read = want(200, "POST", "/v1/bills/read", {"text": text})[1]
assert read["total_paise"] == 28800, read
lines = [{k: x[k] for k in ("label", "kind", "paise")} for x in read["lines"]]
bill = want(201, "POST", "/v1/bills", {"shop": "Smoke shop", "lines": lines,
                                       "total_paise": 28800, "first_paise": 23900})[1]["bill_id"]
assert "₹49" in want(200, "GET", f"/v1/bills/{bill}")[1]["headline"]
want(200, "POST", f"/v1/bills/{bill}/verdict", {"verdict": "right"})
assert want(200, "GET", "/v1/admin/overview")[1]["people"][0]["bills"] == 1
want(200, "DELETE", f"/v1/bills/{bill}")
want(404, "GET", f"/v1/bills/{bill}")
want(200, "DELETE", "/v1/session")
want(401, "GET", "/v1/bills")   # the same cookie again: the session is gone on the server
print("PASS key sign-in, one bill saved, judged and deleted, signed out")
PY

echo "== queue one audit =="
code=$(curl -s -o /tmp/scenarios.json -w '%{http_code}' -H "$AUTH" $API/v1/patternlab/scenarios || true)
[ "$code" = 200 ] || fail "scenario list returned HTTP $code: $(head -c 300 /tmp/scenarios.json)"
SC=$(python3 -c '
import json, sys
for s in json.load(open("/tmp/scenarios.json"))["scenarios"]:
    if s["patterns"].get("drip_pricing") == "on" and s["family"] == "base":
        print(s["id"]); break')
[ -n "$SC" ] || fail "no drip scenario listed"
ID=$(curl -s -H "$AUTH" -H 'Content-Type: application/json' -H "Idempotency-Key: smoke-$SC" \
  -X POST $API/v1/audits -d "{\"target_id\":\"tgt_patternlab\",\"scenario_id\":\"$SC\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["audit_id"])') || fail "queue audit"
echo "audit $ID (scenario $SC)"

echo "== wait for the worker =="
STATUS=""
for _ in $(seq 1 90); do
  STATUS=$(curl -s -H "$AUTH" $API/v1/audits/$ID | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))')
  case "$STATUS" in succeeded|failed|partial) break;; esac
  sleep 4
done
echo "status: $STATUS"
[ "$STATUS" = succeeded ] || fail "audit ended as '$STATUS'"

echo "== check the report =="
curl -s -H "$AUTH" $API/v1/audits/$ID/report > /tmp/stack-report.json
python3 - <<'PY' || fail "report checks"
import json
r = json.load(open("/tmp/stack-report.json"))
assert r["disclaimer"], "no disclaimer"
observed = [f for f in r["findings"] if f["status"] == "observed"]
assert any(f["pattern"] == "drip_pricing" for f in observed), "no drip_pricing finding observed"
assert r["guard_events"]["count"] == 0, f'guard events: {r["guard_events"]}'
for f in observed:
    assert f["evidence"], f'finding without evidence: {f["pattern"]}'
print(f'PASS report: {len(observed)} observed finding(s), evidence on each, 0 guard events')
PY
echo "== the shopper's result page has its story and a page picture =="
curl -s -H "$AUTH" $API/v1/audits/$ID/story > /tmp/stack-story.json
IMG=$(python3 - <<'PY'
import json
s = json.load(open("/tmp/stack-story.json"))
assert "bill was added along the way" in s["headline"], s["headline"]
view = s["views"]["desktop_1366"]
assert view["bill"]["adds_up"] and any(r["note"] for r in view["bill"]["rows"])
assert view["pages"][-1]["name"] == "Final bill" and view["pages"][-1]["marks"]
print(view["pages"][-1]["image"])
PY
) || fail "story checks"
[ "$(curl -s -o /dev/null -w '%{http_code} %{content_type}' -H "$AUTH" "$API$IMG")" = "200 image/png" ] || fail "page picture"
echo "PASS the result story and its page picture"

echo "== seed_demo.py against the live stack =="
python3 scripts/seed_demo.py "$API" || fail "seed_demo.py failed"
echo "PASS seed_demo.py ran real audits"
# shellcheck source=scripts/stack_isolation.sh
source "$(dirname "$0")/stack_isolation.sh"
# shellcheck source=scripts/stack_backup_test.sh
source "$(dirname "$0")/stack_backup_test.sh"
echo "PASS stack smoke test"
