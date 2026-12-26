#!/usr/bin/env bash
# Validates the deployment overlay WITHOUT starting anything: `docker compose config` only
# renders the merged file. Then asserts the properties that matter for safety.
set -euo pipefail
cd "$(dirname "$0")/.."
FILES=(-f docker-compose.yml -f docker-compose.stack.yml -f deploy/docker-compose.prod.yml)
out="$(docker compose "${FILES[@]}" --profile stack --profile edge config)"
fail() { echo "::error::deploy config: $1"; exit 1; }

# Only the edge may publish on a public interface; everything else is loopback or nothing.
python3 - "$out" <<'PY' || fail "unexpected published port"
import sys, yaml
cfg = yaml.safe_load(sys.argv[1])
for name, svc in cfg["services"].items():
    for p in svc.get("ports", []) or []:
        host = p.get("host_ip", "") if isinstance(p, dict) else str(p)
        if name == "edge":
            continue
        assert host.startswith("127.0.0.1"), (name, p)
api = cfg["services"]["api"]
assert api["environment"]["CL_TRUSTED_PROXIES"] == "172.30.10.2/32", "trusted proxies"
assert "db" not in {k for k, v in cfg["services"].items() if v.get("ports")}, "db published"
# Third-party targets stay disabled: the egress proxy keeps the dev profile (PatternLab only).
vols = [str(v) for v in cfg["services"]["proxy"]["volumes"]]
assert any("proxy/dev" in v for v in vols), "proxy must stay on the dev allow-list"
assert cfg["services"]["worker"]["environment"]["CL_PROFILE"] == "dev", "worker profile"
b = cfg["services"]["browser"]
assert not b.get("ports") and not b.get("volumes"), "browser must publish nothing and mount nothing"
assert set(b["networks"]) == {"runner_net", "ctl_net"}, "browser networks"
assert "runner_net" not in cfg["services"]["worker"]["networks"], "worker must not sit on runner_net"
# SEC-11: the API (which holds the admin token and the database password) has no internet route:
# every network it joins is internal, and it publishes nothing.
nets = cfg["networks"]
for n in api["networks"]:
    assert nets[n].get("internal") is True, f"api is on a non-internal network: {n}"
assert not api.get("ports"), "api must publish nothing in the deployment overlay"
assert api["environment"]["CL_SIGNIN_PROXY"] == "http://signin-proxy:4750", "sign-in proxy"
assert "proxy/signin" in str(cfg["services"]["signin-proxy"]["volumes"]), "sign-in allow-list"
assert "@sha256:" in cfg["services"]["edge"]["image"], "edge image must be pinned by digest"
assert set(cfg["services"]["edge"]["networks"]) == {"edge_net", "public_net"}, "edge networks"
PY

# The edge itself: ask the pinned Caddy image to parse and validate the Caddyfile (review SEC-05).
# Nothing is started; the image tag is read from the compose file so the check follows the pin.
EDGE_IMAGE="$(python3 - "$out" <<'PY'
import sys, yaml
print(yaml.safe_load(sys.argv[1])["services"]["edge"]["image"])
PY
)"
docker run --rm -e CL_EDGE_HOST=checkoutlens.example.test \
  -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" "$EDGE_IMAGE" \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/caddy-validate.txt 2>&1 \
  || { cat /tmp/caddy-validate.txt; fail "Caddyfile did not validate"; }
# And it must still redact credentials: the adapted config must carry both delete filters.
docker run --rm -e CL_EDGE_HOST=checkoutlens.example.test \
  -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" "$EDGE_IMAGE" \
  caddy adapt --config /etc/caddy/Caddyfile --adapter caddyfile 2>/dev/null > /tmp/caddy-adapted.json
python3 - <<'PY' || fail "Caddy log filter does not delete Authorization and Cookie"
import json
text = json.dumps(json.load(open("/tmp/caddy-adapted.json")))
assert "request>headers>Authorization" in text and "request>headers>Cookie" in text
assert '"delete"' in text
PY
echo "deploy config ok"
