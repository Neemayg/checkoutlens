#!/usr/bin/env bash
# Phase 3 network acceptance tests that need Docker (T3.1 through the proxy,
# T3.8-T3.16) against Stripe Smokescreen v1.0.1. Run from the repo root:
#   bash scripts/g3_docker_tests.sh 2>&1 | tee g3-run.log
# Exits non-zero if any check fails or the canary receives any request.
set -uo pipefail
C="docker compose -f docker-compose.yml -f docker-compose.g3.yml --profile g3"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-unused-by-g3}"
fail=0
cleanup() { $C down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== versions =="
docker version --format 'docker {{.Server.Version}}'
docker compose version

echo "== pull Smokescreen and record its digest (pin it in docker-compose*.yml) =="
docker pull -q ghcr.io/stripe/smokescreen:v1.0.1 || { echo "FAIL could not pull Smokescreen"; exit 1; }
docker image inspect --format 'smokescreen digest: {{index .RepoDigests 0}}' ghcr.io/stripe/smokescreen:v1.0.1

echo "== build test images =="
$C build patternlab probe || { echo "FAIL image build"; exit 1; }

echo "== start the stack =="
$C up -d proxy proxy-prod patternlab canary fakedns || { echo "FAIL compose up"; exit 1; }

echo "== probe (runs on runner_net; its only way out is the proxy) =="
$C run --rm probe 2>&1 | tee /tmp/g3-probe.log; probe_rc=${PIPESTATUS[0]}
# On GitHub Actions, surface each failed check as an annotation (readable without log access).
if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
  grep '^FAIL' /tmp/g3-probe.log | head -40 | while read -r line; do echo "::error title=G3 probe::$line"; done
fi
[ "$probe_rc" -eq 0 ] || { echo "FAIL probe reported failures (exit $probe_rc)"; fail=1; }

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

if [ "$fail" -eq 0 ]; then echo "== G3 Docker network tests: all passed =="; else echo "== G3 Docker network tests: FAILED =="; fi
exit $fail
