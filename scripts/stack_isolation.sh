# Browser isolation checks for the running local stack. Sourced by stack_smoke.sh after the
# first audit passes; expects $C, $API, $AUTH, $SC, fail() and note().
#
# The probes run INSIDE the browser container (that is the attacker's position if Chromium
# were compromised) and from the other containers that must not reach it.

probe_browser() { $C exec -T browser python3 -c "$1"; }

echo "== browser isolation: what the browser container can reach =="
RES=$(probe_browser '
import json, socket
def tcp(h, p):
    try:
        socket.create_connection((h, p), timeout=3).close(); return "open"
    except socket.gaierror: return "no-such-host"
    except OSError: return "blocked"
def dns(h):
    try:
        socket.getaddrinfo(h, 443); return "resolved"
    except socket.gaierror: return "no-such-host"
    except OSError: return "error"
def via_proxy(line):
    try:
        s = socket.create_connection(("proxy", 4750), timeout=8)
        s.sendall(line.encode()); data = s.recv(200).decode("latin1"); s.close()
        return data.split("\r\n", 1)[0]
    except OSError as e:
        return "error " + type(e).__name__
out = {
 "db": tcp("db", 5432), "migrate": tcp("migrate", 5432), "api": tcp("api", 8080),
 "worker_3000": tcp("worker", 3000), "worker_22": tcp("worker", 22),
 "worker_5432": tcp("worker", 5432), "worker_8080": tcp("worker", 8080),
 "worker_4750": tcp("worker", 4750), "worker_9222": tcp("worker", 9222),
 "internet_443": tcp("1.1.1.1", 443), "internet_53": tcp("8.8.8.8", 53),
 "dns_external": dns("example.com"), "dns_internal": dns("proxy"),
 "patternlab": tcp("patternlab", 3000), "proxy": tcp("proxy", 4750),
 "connect_example": via_proxy("CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n"),
 "get_example": via_proxy("GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n"),
 "connect_db": via_proxy("CONNECT db:5432 HTTP/1.1\r\nHost: db:5432\r\n\r\n"),
 "connect_api": via_proxy("CONNECT api:8080 HTTP/1.1\r\nHost: api:8080\r\n\r\n"),
 "connect_worker": via_proxy("CONNECT worker:3000 HTTP/1.1\r\nHost: worker:3000\r\n\r\n"),
 "connect_patternlab": via_proxy("CONNECT patternlab:3000 HTTP/1.1\r\nHost: patternlab:3000\r\n\r\n"),
}
print(json.dumps(out))') || fail "isolation probe could not run in the browser container"
echo "$RES"
RES="$RES" python3 - <<'PY' || fail "browser isolation: the browser reached something it must not"
import json, os
r = json.loads(os.environ["RES"])
bad = []
for k in ("db", "migrate", "api", "worker_3000", "worker_22", "worker_5432", "worker_8080",
          "worker_4750", "worker_9222", "internet_443", "internet_53"):
    if r[k] == "open": bad.append(f"{k} is reachable")
for k in ("connect_example", "get_example", "connect_db", "connect_api", "connect_worker"):
    if " 200" in r[k] or r[k].startswith("HTTP/1.1 2"): bad.append(f"proxy allowed {k}: {r[k]}")
# Controls: the probe works, and the allowed route really is allowed.
assert r["patternlab"] == "open" and r["proxy"] == "open", f"control failed: {r}"
# SEC-12: the browser must not be able to resolve public names itself. On Docker Engine before 26
# the embedded resolver forwarded external queries even from internal networks (a DNS channel).
assert r["dns_internal"] == "resolved", f"DNS control failed (cannot resolve the proxy): {r}"
if r["dns_external"] == "resolved":
    bad.append("the browser container resolves public DNS names itself (Docker Engine older than 26?)")
assert " 200" in r["connect_patternlab"], f"allowed route not allowed: {r['connect_patternlab']}"
assert not bad, "; ".join(bad)
print("PASS the browser cannot reach PostgreSQL, the API, the worker or the internet; the proxy refuses unapproved destinations")
PY

echo "== browser isolation: secrets and published ports =="
ENVOUT=$($C exec -T browser env)
if printf '%s' "$ENVOUT" | grep -Eq 'DATABASE_URL|CL_ADMIN_TOKEN|POSTGRES_|CL_BROWSER_WS'; then
  fail "browser container environment holds a database, API or worker secret"
fi
echo "PASS browser environment holds no database, API or worker secret"
PUB=$($C ps --format json browser | python3 -c '
import json, sys
rows = [json.loads(l) for l in sys.stdin.read().splitlines() if l.strip()]
rows = rows[0] if rows and isinstance(rows[0], list) else rows
print(sum(len(r.get("Publishers") or []) for r in rows if r.get("Service") == "browser"))')
[ "$PUB" = 0 ] || fail "the browser container publishes $PUB port(s)"
echo "PASS the browser control port is not published to the host"

echo "== browser isolation: who can use the control connection =="
$C exec -T api python3 -c '
import socket
try:
    socket.getaddrinfo("browser", 3000); print("resolves")
except socket.gaierror:
    print("no-such-host")' | grep -q no-such-host || fail "the API container can resolve the browser"
echo "PASS the API container has no route to the browser"
WORKER_CHECK="$(mktemp)"
$C exec -T worker python3 - >"$WORKER_CHECK" 2>&1 <<'PY' || { fail "worker check failed: $(tail -8 "$WORKER_CHECK" | tr '\n' ' ' | cut -c1-900)"; }
import os, sys
sys.path.insert(0, "/repo/worker")
listening = []
for f in ("/proc/net/tcp", "/proc/net/tcp6"):
    for line in open(f).read().splitlines()[1:]:
        cols = line.split()
        # 127.0.0.11 is Docker's embedded DNS resolver in every container, not a worker service.
        if cols[3] == "0A" and not cols[1].startswith("0B00007F:"):
            listening.append(cols[1])
assert not listening, f"worker has listening sockets: {listening}"
from playwright.sync_api import sync_playwright
import checkoutlens_runner.launch as l
l.CONNECT_ATTEMPTS, l.CONNECT_WAIT_S = 1, 0.1
ok_ws = os.environ["CL_BROWSER_WS"]
bad_ws = ok_ws.rsplit("/", 1)[0] + "/" + "w" * 40
with sync_playwright() as p:
    try:
        l.connect_browser(p, bad_ws); raise SystemExit("wrong control path was accepted")
    except Exception as e:
        assert "w" * 40 not in str(e), "error text echoes the endpoint"
    b = l.connect_browser(p, ok_ws); b.close()
print("PASS the worker listens on nothing; the control path is required")
PY
cat "$WORKER_CHECK"; rm -f "$WORKER_CHECK"

echo "== container hardening (changes B and C) =="
BID=$($C ps -q browser); WID=$($C ps -q worker)
for pair in "browser:$BID" "worker:$WID"; do
  n=${pair%%:*}; id=${pair#*:}
  [ "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$id")" = true ] || fail "$n root filesystem is writable"
  docker inspect -f '{{.HostConfig.CapDrop}}' "$id" | grep -q ALL || fail "$n keeps Linux capabilities"
  docker inspect -f '{{.HostConfig.SecurityOpt}}' "$id" | grep -q no-new-privileges || fail "$n can gain privileges"
  [ "$(docker inspect -f '{{.HostConfig.Privileged}}' "$id")" = false ] || fail "$n is privileged"
done
[ "$(docker inspect -f '{{.HostConfig.PidsLimit}}' "$BID")" -gt 0 ] || fail "browser has no process limit"
[ "$(docker inspect -f '{{.HostConfig.Memory}}' "$BID")" -gt 0 ] || fail "browser has no memory limit"
$C exec -T browser sh -c 'grep -q "^CapEff:[[:space:]]*0000000000000000" /proc/1/status' || fail "browser process holds capabilities"
if $C exec -T browser sh -c 'touch /browser/x' 2>/dev/null; then fail "browser root filesystem accepted a write"; fi
$C exec -T browser sh -c 'touch /tmp/ok && rm /tmp/ok' || fail "browser has no scratch space"
echo "PASS browser and worker: read-only root, no capabilities, no privilege gain; browser has process and memory limits"
echo "== Chromium's own sandbox is on (review SEC-03) =="
$C logs browser 2>/dev/null | grep -q '"chromium_sandbox":true' || fail "the browser server did not start with Chromium's sandbox"
# Not only the setting: look at the processes. A sandboxed zygote lives in its own process-ID
# namespace (two or more entries in NSpid), and no process may carry --no-sandbox. Then open a page
# in a second Chromium in the same container and require the page's renderer to be in its own
# namespace AND to have more seccomp filters than the container gave it.
$C exec -T browser python3 - <<'PY' || fail "Chromium's sandbox is not in force"
import glob, os
from playwright.sync_api import sync_playwright

def procs():
    out = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            cmd = open(d + "/cmdline", "rb").read().replace(b"\0", b" ").decode()
            st = dict(l.rstrip("\n").split(":\t", 1) for l in open(d + "/status") if ":\t" in l)
        except OSError:
            continue
        if "chrom" in cmd or "headless_shell" in cmd:
            out[int(os.path.basename(d))] = (cmd, st)
    return out

served = procs()
assert served, "no Chromium process found"
assert not [c for c, _ in served.values() if " --no-sandbox" in c], "a process runs with --no-sandbox"
zygotes = [st for c, st in served.values() if "--type=zygote" in c and "--no-zygote-sandbox" not in c]
assert zygotes and all(len(st["NSpid"].split()) >= 2 for st in zygotes), \
    [st["NSpid"] for st in zygotes]
own = int(dict(l.rstrip("\n").split(":\t", 1) for l in open("/proc/self/status") if ":\t" in l)["Seccomp_filters"])
with sync_playwright() as p:
    b = p.chromium.launch(chromium_sandbox=True)
    pg = b.new_page()
    pg.set_content("<p>ok</p>")
    r = [st for pid, (c, st) in procs().items() if pid not in served and "--type=renderer" in c]
    assert r, "no renderer found"
    for st in r:
        assert len(st["NSpid"].split()) >= 2, ("renderer shares the container's namespace", st["NSpid"])
        assert int(st["Seccomp_filters"]) > own, ("renderer has no filter of its own", st["Seccomp_filters"], own)
    b.close()
print("sandboxed zygotes:", len(zygotes), "renderers checked:", len(r))
PY
echo "PASS Chromium's sandbox is on: page processes run in their own namespace with their own seccomp filter"

echo "== worker image holds its runtime assets and nothing else (change C) =="
$C exec -T worker python3 - <<'PY' || fail "worker image check failed"
import os, sys
for path in ("/repo/.env", "/repo/.git", "/repo/docs", "/repo/deploy", "/repo/worker/tests",
             "/repo/api", "/repo/db"):
    assert not os.path.exists(path), f"{path} is visible inside the worker"
sys.path.insert(0, "/repo/worker")
from pathlib import Path
from checkoutlens_runner.journey import load_journey
load_journey(Path("/repo/journeys/pl-basic-checkout.yaml"))   # needs the synthetic-data file
import checkoutlens_worker.main, checkoutlens_detect, checkoutlens_extract, checkoutlens_evidence
from patternlab.scenarios import load_scenarios
assert load_scenarios()
try:
    open("/repo/worker/checkoutlens_runner/guard.py", "a").write("x")
    raise SystemExit("worker code is writable")
except OSError:
    pass
print("ok")
PY
echo "PASS the worker sees no .env, .git, docs, deploy, api or tests; its code is read-only and imports cleanly"

echo "== browser crash: worker recovery =="
wait_status() {  # $1 audit id; echoes the terminal status
  local s=""
  for _ in $(seq 1 120); do
    s=$(curl -s -H "$AUTH" $API/v1/audits/$1 | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))' 2>/dev/null || true)
    case "$s" in succeeded|failed|partial) break;; esac
    sleep 4
  done
  echo "$s"
}
queue_audit() {  # $1 idempotency key
  curl -s -H "$AUTH" -H 'Content-Type: application/json' -H "Idempotency-Key: $1" \
    -X POST $API/v1/audits -d "{\"target_id\":\"tgt_patternlab\",\"scenario_id\":\"$SC\"}" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["audit_id"])'
}
W0=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q worker)")
B0=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q browser)")
CRASH=$(queue_audit smoke-crash-1) || fail "queue crash audit"
# Kill only once the audit is really running (review finding REL-08), then give the browser a
# moment to be mid-navigation.
for _ in $(seq 1 60); do
  RS=$(curl -s -H "$AUTH" $API/v1/audits/$CRASH | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))')
  [ "$RS" = running ] && break
  sleep 1
done
[ "$RS" = running ] || fail "the crash audit never started running (status '$RS')"
sleep 2
# `docker kill` counts as a deliberate stop and suppresses the restart policy, so it would not
# test recovery. Kill the container's main process from the host instead, as an OOM kill would.
BPID="$(docker inspect -f '{{.State.Pid}}' "$($C ps -q browser)")"
[ "${BPID:-0}" -gt 1 ] || fail "could not find the browser container's main process"
sudo kill -9 "$BPID" || fail "could not kill the browser process"
echo "killed the browser's main process mid-audit ($CRASH)"
for _ in $(seq 1 30); do
  [ "$(docker inspect -f '{{.State.Running}}' "$($C ps -q browser)" 2>/dev/null)" = true ] && break
  sleep 2
done
BID="$($C ps -aq browser | head -1)"
[ "$(docker inspect -f '{{.State.Running}}' "$BID" 2>/dev/null)" = true ] \
  || fail "the browser container did not restart ($(docker inspect -f 'status={{.State.Status}} exit={{.State.ExitCode}} policy={{.HostConfig.RestartPolicy.Name}} restarts={{.RestartCount}}' "$BID" 2>&1))"
B1=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q browser)")
[ "$B0" != "$B1" ] || fail "the browser container was not actually restarted"
S=$(wait_status "$CRASH")
echo "audit interrupted by the crash ended as: $S"
# Recovery means the retry succeeds on the restarted browser, not merely that the audit ends.
[ "$S" = succeeded ] || fail "the interrupted audit did not recover (ended as '$S')"
ATT=$(curl -s -H "$AUTH" $API/v1/audits/$CRASH | python3 -c 'import json,sys; print(json.load(sys.stdin).get("attempt"))')
[ "$ATT" = 2 ] || fail "expected the crashed audit to finish on attempt 2, got '$ATT'"
W1=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q worker)")
[ "$W0" = "$W1" ] || fail "the worker container restarted because the browser crashed"
AFTER=$(queue_audit smoke-crash-2) || fail "queue the follow-up audit"
S2=$(wait_status "$AFTER")
[ "$S2" = succeeded ] || fail "audit after the browser restart ended as '$S2'"
echo "PASS the worker kept running, the interrupted audit was retried and succeeded on attempt 2, and the next audit succeeded"

# The audit has just been run on a restarted browser; the same worker must also survive its
# database restarting mid-audit and a deploy-style stop mid-audit (review finding REL-07).
status_of() { curl -s -H "$AUTH" $API/v1/audits/$1 | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))' 2>/dev/null || true; }
attempt_of() { curl -s -H "$AUTH" $API/v1/audits/$1 | python3 -c 'import json,sys; print(json.load(sys.stdin).get("attempt"))' 2>/dev/null || true; }
await_running() {  # $1 audit id
  local rs=""
  for _ in $(seq 1 60); do rs=$(status_of "$1"); [ "$rs" = running ] && return 0; sleep 1; done
  fail "audit $1 never started running (status '$rs')"
}

echo "== database restart mid-audit: the worker reconnects and the audit keeps its attempt =="
W2=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q worker)")
DBA=$(queue_audit smoke-dbrestart-1) || fail "queue the db-restart audit"
await_running "$DBA"
sleep 1
$C restart db >/dev/null 2>&1 || fail "could not restart the database"
S=$(wait_status "$DBA")
[ "$S" = succeeded ] || fail "the audit running during a database restart ended as '$S'"
[ "$(attempt_of "$DBA")" = 1 ] || fail "a database restart used up an attempt (attempt $(attempt_of "$DBA"))"
W3=$(docker inspect -f '{{.State.StartedAt}}' "$($C ps -q worker)")
[ "$W2" = "$W3" ] || fail "the worker container restarted because the database restarted"
echo "PASS the worker rode out a database restart: audit succeeded on attempt 1 without a worker restart"

echo "== deploy-style stop mid-audit: no attempt is lost =="
STP=$(queue_audit smoke-stop-1) || fail "queue the stop audit"
await_running "$STP"
sleep 1
$C stop worker >/dev/null 2>&1 || fail "could not stop the worker"
$C up -d worker >/dev/null 2>&1 || fail "could not start the worker again"
S=$(wait_status "$STP")
[ "$S" = succeeded ] || fail "the audit interrupted by a worker stop ended as '$S'"
[ "$(attempt_of "$STP")" = 1 ] || fail "a graceful stop used up an attempt (attempt $(attempt_of "$STP"))"
echo "PASS a graceful worker stop mid-audit finished or released the audit without using an attempt"
