"""Static check of the stack's network topology: the browser is isolated from privileged services.

Runs without Docker. `scripts/stack_isolation.sh` proves the same things against the running
stack in CI; this catches a bad edit before anything is built.
"""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(*files: str) -> dict[str, Any]:
    merged: dict[str, Any] = {"services": {}, "networks": {}}
    for f in files:
        d = yaml.safe_load((ROOT / f).read_text())
        for name, svc in (d.get("services") or {}).items():
            cur = merged["services"].setdefault(name, {})
            for k, v in svc.items():
                if isinstance(v, dict) and isinstance(cur.get(k), dict):
                    cur[k].update(v)
                elif isinstance(v, list) and isinstance(cur.get(k), list):
                    cur[k] = cur[k] + [x for x in v if x not in cur[k]]
                else:
                    cur[k] = v
        merged["networks"].update(d.get("networks") or {})
    return merged


def _nets(svc: dict[str, Any]) -> set[str]:
    n = svc.get("networks", [])
    return set(n if isinstance(n, list) else n.keys())


BASE = ("docker-compose.yml", "docker-compose.stack.yml")
SECRET_WORDS = ("DATABASE_URL", "CL_ADMIN_TOKEN", "POSTGRES")


def test_browser_has_no_route_to_the_database_or_api() -> None:
    cfg = _load(*BASE)
    browser, nets = cfg["services"]["browser"], cfg["networks"]
    assert _nets(browser) == {"runner_net", "ctl_net"}
    for other in ("db", "migrate", "api"):
        assert not (_nets(browser) & _nets(cfg["services"][other]) - {"runner_net"}), other
    assert "app_net" not in _nets(browser) and "web_net" not in _nets(browser)
    assert nets["ctl_net"].get("internal") is True


def test_only_the_worker_shares_the_control_network_with_the_browser() -> None:
    cfg = _load(*BASE)
    sharing = {n for n, s in cfg["services"].items() if "ctl_net" in _nets(s)}
    assert sharing == {"browser", "worker"}


def test_worker_no_longer_sits_on_the_browser_side_network() -> None:
    cfg = _load(*BASE)
    assert _nets(cfg["services"]["worker"]) == {"app_net", "ctl_net"}


def test_browser_has_no_secrets_ports_or_volumes() -> None:
    b = _load(*BASE)["services"]["browser"]
    assert not b.get("ports") and not b.get("volumes")
    env = b.get("environment", {})
    assert set(env) == {"CL_PROXY_SERVER", "CL_BROWSER_TOKEN"}
    assert not any(w in k for k in env for w in SECRET_WORDS)
    assert env["CL_PROXY_SERVER"] == "http://proxy:4750"


def test_browser_traffic_stays_behind_the_proxy_and_dev_allowlist() -> None:
    cfg = _load(*BASE)
    assert "proxy/dev" in str(cfg["services"]["proxy"]["volumes"])
    assert cfg["services"]["worker"]["environment"]["CL_PROFILE"] == "dev"


def test_deployment_overlay_does_not_widen_the_browser() -> None:
    cfg = _load(*BASE, "deploy/docker-compose.prod.yml")
    assert _nets(cfg["services"]["browser"]) == {"runner_net", "ctl_net"}
    assert not cfg["services"]["browser"].get("ports")
    assert _nets(cfg["services"]["edge"]) == {"edge_net"}
