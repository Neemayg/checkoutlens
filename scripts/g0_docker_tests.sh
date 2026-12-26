#!/usr/bin/env bash
# Phase 0 acceptance tests that need Docker: T0.4 (no runner egress) and
# T0.6 (migrations up/down/up). Run from the repo root with Docker running.
set -euo pipefail

if [ ! -f .env ]; then
  echo "No .env found; creating a throwaway one for this test run."
  printf 'POSTGRES_USER=checkoutlens\nPOSTGRES_DB=checkoutlens\nPOSTGRES_PASSWORD=%s\n' \
    "$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 24)" > .env
fi

set -a; . ./.env; set +a
# Its own Compose project: this script wipes its storage at the end, and the demo's must survive.
export COMPOSE_PROJECT_NAME=checkoutlens-g0

cleanup() { docker compose --profile test down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT

echo "== compose config validates =="
docker compose --profile test config --quiet && echo "PASS compose config"

echo "== T0.4: runner network has no direct internet =="
docker compose --profile test run --rm runner-nettest

echo "== T0.6: migrations up -> down -> up on a clean DB =="
docker compose up -d --wait db
psql_run() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-checkoutlens}" -d "${POSTGRES_DB:-checkoutlens}" -q "$@"; }
for m in 0001_init.up 0002_runs.up 0003_evidence.up 0004_reviews.up 0005_eval.up \
         0006_eval_batch_b.up 0007_guard_ws_indexes.up 0008_jobs_retry_backoff.up 0009_idempotency_request_hash.up 0010_text_retention.up 0011_run_progress.up 0012_accounts_bills.up \
         0012_accounts_bills.down 0011_run_progress.down 0010_text_retention.down 0009_idempotency_request_hash.down 0008_jobs_retry_backoff.down 0007_guard_ws_indexes.down 0006_eval_batch_b.down 0005_eval.down 0004_reviews.down \
         0003_evidence.down 0002_runs.down 0001_init.down \
         0001_init.up 0002_runs.up 0003_evidence.up 0004_reviews.up 0005_eval.up \
         0006_eval_batch_b.up 0007_guard_ws_indexes.up 0008_jobs_retry_backoff.up 0009_idempotency_request_hash.up 0010_text_retention.up 0011_run_progress.up 0012_accounts_bills.up; do
  psql_run -f "/migrations/$m.sql"
done
n=$(psql_run -tA -c "select count(*) from information_schema.tables where table_schema = 'public'")
[ "$n" = "14" ] || { echo "FAIL T0.6: expected 14 tables, got $n"; exit 1; }
# Decision 6 is enforced by the schema: enabling a third-party target must fail.
if psql_run -c "insert into targets(id,name,kind,base_url,enabled) values ('x','x','third_party_public','https://example.com',true)" 2>/dev/null; then
  echo "FAIL T0.6: third-party target could be enabled"; exit 1
fi
echo "PASS T0.6: migrations 0001-0012 up/down/up; third-party enable blocked by constraint"

echo "== G0 Docker tests: all passed =="
