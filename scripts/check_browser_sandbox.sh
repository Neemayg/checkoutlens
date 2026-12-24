#!/usr/bin/env bash
# Does Chromium's sandbox work on THIS machine's Docker? (review SEC-03)
# Builds the browser image, starts one throw-away container with the same restrictions as the
# stack, inspects the running processes, and removes the container. No network, no .env, no volumes.
#   bash scripts/check_browser_sandbox.sh
set -euo pipefail
cd "$(dirname "$0")/.."
IMG=checkoutlens-sandbox-check
docker build -q -f docker/browser.Dockerfile -t "$IMG" . >/dev/null
TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')"
CID="$(docker run -d --init --network none --read-only --tmpfs /tmp:exec,size=512m --shm-size 1g \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --security-opt "seccomp=docker/browser/seccomp_profile.json" \
  --pids-limit 512 --memory 2g -e HOME=/tmp -e CL_CHROMIUM_SANDBOX=1 \
  -e CL_PROXY_SERVER=http://127.0.0.1:9 -e CL_BROWSER_TOKEN="$TOKEN" "$IMG")"
trap 'docker rm -f "$CID" >/dev/null' EXIT
for _ in $(seq 1 30); do
  docker logs "$CID" 2>&1 | grep -q '"chromium_sandbox":true' && break
  [ "$(docker inspect -f '{{.State.Running}}' "$CID")" = true ] || break
  sleep 1
done
echo "host: $(uname -sm); docker: $(docker version -f '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}, kernel {{.Server.KernelVersion}}')"
if docker exec -i "$CID" python3 - < scripts/browser_sandbox_check.py; then
  echo "PASS Chromium's sandbox is in force on this machine"
else
  docker logs "$CID" 2>&1 | tail -5
  echo "FAIL Chromium's sandbox is NOT in force on this machine"; exit 1
fi
