#!/usr/bin/env bash
# CheckoutLens on your own machine, with the PatternLab demo store. Needs Docker with Compose.
#   bash scripts/demo.sh         start, run six example audits, print the address
#   bash scripts/demo.sh token   print the sign-in token
#   bash scripts/demo.sh check   show Docker's memory, each container's state and recent errors
#   bash scripts/demo.sh stop    stop it; audits are kept for next time
# The first start writes .env with random passwords. It stays on this machine: git ignores it.
set -euo pipefail
cd "$(dirname "$0")/.."
C="docker compose -f docker-compose.yml -f docker-compose.stack.yml --profile stack"
URL=http://127.0.0.1:8080
value() { sed -n "s/^$1=//p" .env | head -1; }
random() { LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 40 || true; }

case "${1:-start}" in
  token) [ -f .env ] || { echo "No .env yet: run  bash scripts/demo.sh  first."; exit 1; }
         value CL_ADMIN_TOKEN; exit 0 ;;
  stop)  $C down --remove-orphans; exit 0 ;;
  check) docker info --format 'Docker has {{.NCPU}} CPUs and {{.MemTotal}} bytes of memory'
         $C ps -a --format 'table {{.Service}}\t{{.Status}}'
         docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}'
         for s in api worker browser db; do
           id="$($C ps -aq "$s")"; [ -n "$id" ] || continue
           docker inspect -f "$s: restarts={{.RestartCount}} out-of-memory={{.State.OOMKilled}}" "$id"
         done
         $C logs --no-log-prefix --tail 8 api worker browser; exit 0 ;;
  start) ;;
  *)     echo "usage: bash scripts/demo.sh [start|token|check|stop]"; exit 2 ;;
esac

docker info >/dev/null 2>&1 || { echo "Docker is not running. Start it, then try again."; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose is missing."; exit 1; }
memory="$(docker info --format '{{.MemTotal}}')"
if [ "$memory" -lt 3500000000 ]; then
  echo "WARNING Docker has only $((memory / 1000000)) MB of memory; the browser alone may use 2000 MB."
  echo "        Give it 6 GB if it stalls. With Colima:  colima stop && colima start --memory 6 --cpu 4"
fi
if [ ! -f .env ]; then
  (umask 077
   { echo "POSTGRES_USER=checkoutlens"; echo "POSTGRES_DB=checkoutlens"
     for v in POSTGRES_PASSWORD CL_ADMIN_TOKEN CL_BROWSER_TOKEN CL_MIGRATOR_DB_PASSWORD \
              CL_API_DB_PASSWORD CL_WORKER_DB_PASSWORD; do echo "$v=$(random)"; done; } > .env)
  echo "wrote .env with new random passwords"
fi

echo "Building and starting. The first time takes several minutes."
log="$(mktemp)"
if ! $C up -d --build --wait >"$log" 2>&1; then
  tail -30 "$log"; $C ps -a; echo "FAIL the stack did not start"; exit 1
fi
rm -f "$log"
# Adding a site is an operator task, so it uses the owner role: the worker is not allowed to.
DATABASE_URL="postgresql://cl_migrator:$(value CL_MIGRATOR_DB_PASSWORD)@db:5432/$(value POSTGRES_DB)"
export DATABASE_URL
$C exec -T -e DATABASE_URL worker python3 /repo/scripts/seed_patternlab_target.py http://patternlab:3000
echo "Running six example audits. This takes a few minutes."
CL_ADMIN_TOKEN="$(value CL_ADMIN_TOKEN)" python3 scripts/seed_demo.py "$URL"
echo
echo "READY  open $URL/ui/  and sign in with the token from:  bash scripts/demo.sh token"
