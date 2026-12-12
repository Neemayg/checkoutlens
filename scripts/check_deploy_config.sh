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
PY
echo "deploy config ok"
