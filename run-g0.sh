#!/usr/bin/env bash
# Runs every Phase 0 (G0) check on macOS and writes g0-run.log in this folder.
# Safe to re-run. Never prints the database password. Does not push anything.
cd "$(dirname "$0")"
# Its own Compose project: this script wipes its storage at the end, and the demo's must survive.
export COMPOSE_PROJECT_NAME=checkoutlens-run-g0
[ -d .git ] || git init -q -b main   # local only; nothing is committed or pushed
{
  echo "== date: $(date -u +%FT%TZ) =="
  echo "== versions =="; sw_vers 2>/dev/null | tr '\n' ' '; echo
  docker version --format 'docker server {{.Server.Version}}' || { echo "DOCKER NOT RUNNING - start Docker Desktop and re-run"; exit 1; }
  docker compose version; python3 --version; git --version

  echo "== python env =="
  python3 -m venv .venv && . .venv/bin/activate && pip install -q -r requirements-dev.txt && echo "deps ok"

  echo "== T0.1-T0.3, T0.5: hygiene, lint, types, unit tests =="
  python scripts/check_repo_hygiene.py; echo "hygiene exit=$?"
  ruff check .; echo "ruff exit=$?"
  mypy; echo "mypy exit=$?"
  pytest -v; echo "pytest exit=$?"

  echo "== T0.4 + T0.6: docker tests =="
  if [ ! -f .env ]; then
    printf 'POSTGRES_USER=checkoutlens\nPOSTGRES_DB=checkoutlens\nPOSTGRES_PASSWORD=%s\n' \
      "$(LC_ALL=C tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 32)" > .env
    echo "created local .env with a random password (git-ignored, not printed)"
  fi
  bash scripts/g0_docker_tests.sh; echo "g0_docker_tests exit=$?"

  echo "== postgres exposure check =="
  docker compose up -d --wait db >/dev/null 2>&1
  docker compose port db 5432 2>&1 || echo "no published port (expected)"
  docker compose down -v >/dev/null 2>&1

  echo "== .env is ignored by git =="
  git check-ignore -v .env || echo "WARNING: .env NOT ignored"

  echo "== image digests (for pinning) =="
  docker images --digests --format '{{.Repository}}:{{.Tag}} {{.Digest}}' | grep -E 'postgres|busybox|playwright'

  echo "== action SHAs (for pinning) =="
  for r in actions/checkout:v4 actions/setup-python:v5 gitleaks/gitleaks-action:v2; do
    git ls-remote "https://github.com/${r%%:*}" "refs/tags/${r##*:}" "refs/tags/${r##*:}^{}"
  done
  echo "== done =="
} 2>&1 | tee g0-run.log
