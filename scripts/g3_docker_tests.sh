#!/usr/bin/env bash
# Phase 3 network acceptance tests that need Docker (T3.1 through the proxy,
# T3.8-T3.16) against Stripe Smokescreen v1.0.1. Run from the repo root:
#   bash scripts/g3_docker_tests.sh 2>&1 | tee g3-run.log
# Exits non-zero if any check fails or the canary receives any request.
set -uo pipefail
# Its own Compose project: this script wipes its storage at the end, and the demo's must survive.
export COMPOSE_PROJECT_NAME=checkoutlens-g3
C="docker compose -f docker-compose.yml -f docker-compose.g3.yml --profile g3"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-unused-by-g3}"
fail=0
# Print a failure line; on GitHub Actions also emit it as an annotation.
note() { echo "FAIL $1"; [ "${GITHUB_ACTIONS:-}" = "true" ] && echo "::error title=G3 setup::$1" || true; }
cleanup() { $C down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== versions =="
docker version --format 'docker {{.Server.Version}}'
docker compose version

echo "== pull Smokescreen and record its digest (pin it in docker-compose*.yml) =="
out=$(docker pull -q ghcr.io/stripe/smokescreen:v1.0.1@sha256:e62052a184ce5ef97c32b00a32583fc5376d4ca5d9ec941cf9a4566eef0556e8 2>&1) || { note "could not pull Smokescreen: $(echo "$out" | tail -2 | tr '\n' ' ')"; exit 1; }
digest=$(docker image inspect --format '{{index .RepoDigests 0}}' ghcr.io/stripe/smokescreen:v1.0.1@sha256:e62052a184ce5ef97c32b00a32583fc5376d4ca5d9ec941cf9a4566eef0556e8)
echo "smokescreen digest: $digest"
[ "${GITHUB_ACTIONS:-}" = "true" ] && echo "::notice title=Smokescreen digest::$digest"

echo "== build test images =="
$C build patternlab probe > /tmp/g3-build.log 2>&1 || { tail -30 /tmp/g3-build.log; note "image build: $(grep -iE 'error|failed' /tmp/g3-build.log | tail -3 | tr '\n' ' ')"; exit 1; }
tail -3 /tmp/g3-build.log

echo "== start the stack =="
out=$($C up -d proxy proxy-prod patternlab canary fakedns 2>&1) || { echo "$out"; note "compose up: $(echo "$out" | tail -3 | tr '\n' ' ')"; exit 1; }
sleep 3
for s in proxy proxy-prod patternlab canary fakedns; do
  state=$($C ps --format '{{.State}}' "$s" 2>/dev/null)
  echo "$s: $state"
  [ "$state" = "running" ] || { $C logs --no-color --tail 20 "$s"; note "$s is not running ($state): $($C logs --no-color --tail 3 "$s" 2>&1 | tr '\n' ' ')"; fail=1; }
done
[ "$fail" -eq 0 ] || exit 1

echo "== probe (runs on runner_net; its only way out is the proxy) =="
$C run --rm probe 2>&1 | tee /tmp/g3-probe.log; probe_rc=${PIPESTATUS[0]}
# On GitHub Actions, surface each failed check as an annotation (readable without log access).
if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
  grep '^FAIL' /tmp/g3-probe.log | head -40 | while read -r line; do echo "::error title=G3 probe::$line"; done
fi
if [ "$probe_rc" -ne 0 ]; then
  fail=1
  if ! grep -q '^FAIL' /tmp/g3-probe.log; then
    note "probe exited $probe_rc without results: $(tail -8 /tmp/g3-probe.log | tr '\n' ' ' | cut -c1-900)"
  else
    echo "FAIL probe reported failures (exit $probe_rc)"
  fi
fi

echo "== canary: must have received nothing =="
hits=$($C logs --no-color canary | grep -c "CANARY-HIT" || true)
$C logs --no-color canary | grep "CANARY-HIT" || true
if [ "$hits" = "0" ]; then echo "PASS canary: 0 requests reached 172.31.213.20"; else
  echo "FAIL canary: $hits request(s) reached it"; fail=1
  [ "${GITHUB_ACTIONS:-}" = "true" ] && echo "::error title=G3 canary::$hits request(s) reached the canary"
fi

echo "== fake DNS queries (rebinding fixture) =="
$C logs --no-color fakedns | grep -E "rebind|multi" | sed 's/^[^|]*| //' | head -20

echo "== proxy decisions (allow=false expected for every fixture) =="
$C logs --no-color proxy | sed 's/^[^|]*| //' | grep -o '"allow":[a-z]*,[^}]*"decision_reason":"[^"]*"' | sort | uniq -c | sort -rn | head -40
$C logs --no-color proxy-prod | sed 's/^[^|]*| //' | grep -o '"decision_reason":"[^"]*"' | sort | uniq -c | head -10

summary=$(grep -E '^\{"checks"' /tmp/g3-probe.log | tail -1)
if [ "$fail" -eq 0 ]; then echo "== G3 Docker network tests: all passed $summary =="
  [ "${GITHUB_ACTIONS:-}" = "true" ] && echo "::notice title=G3::all passed $summary"
else echo "== G3 Docker network tests: FAILED $summary =="; fi
exit $fail
