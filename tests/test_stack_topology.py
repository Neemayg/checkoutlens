"""Static check of the stack's network topology: the browser is isolated from privileged services.

Runs without Docker. `scripts/stack_isolation.sh` proves the same things against the running
stack in CI; this catches a bad edit before anything is built.
"""

from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


class _Reset:
    """Compose's `!reset`: drop whatever the earlier files set for this key."""


class _Override:
    """Compose's `!override`: replace, do not merge, what the earlier files set."""

    def __init__(self, value: Any) -> None:
        self.value = value


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_constructor("!reset", lambda loader, node: _Reset())
_Loader.add_constructor("!override", lambda loader, node: _Override(
    loader.construct_sequence(node, deep=True) if isinstance(node, yaml.SequenceNode)
    else loader.construct_mapping(node, deep=True)))


def _load(*files: str) -> dict[str, Any]:
    merged: dict[str, Any] = {"services": {}, "networks": {}}
    for f in files:
        d = yaml.load((ROOT / f).read_text(), Loader=_Loader)  # noqa: S506 - safe subclass
        for name, svc in (d.get("services") or {}).items():
            cur = merged["services"].setdefault(name, {})
            for k, v in svc.items():
                if isinstance(v, _Reset):
                    cur.pop(k, None)
                elif isinstance(v, _Override):
                    cur[k] = v.value
                elif isinstance(v, dict) and isinstance(cur.get(k), dict):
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
    assert set(env) == {"CL_PROXY_SERVER", "CL_BROWSER_TOKEN", "HOME", "CL_CHROMIUM_SANDBOX"}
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
    assert _nets(cfg["services"]["edge"]) == {"edge_net", "public_net"}


def test_api_has_no_internet_route_in_the_deployment_overlay() -> None:
    """Review SEC-11: the API holds the admin token and the database password, so every network
    it joins is internal and it publishes nothing. Only the edge has a routable network."""
    cfg = _load(*BASE, "deploy/docker-compose.prod.yml")
    api = cfg["services"]["api"]
    assert _nets(api) == {"app_net", "edge_net", "signin_net"}
    for n in _nets(api):
        assert cfg["networks"][n].get("internal") is True, n
    assert not api.get("ports")
    routable = {n for n, d in cfg["networks"].items() if not d.get("internal")}
    users = {name for name, svc in cfg["services"].items() if routable & _nets(svc)}
    assert "api" not in users and "worker" not in users and "browser" not in users


def test_nothing_else_can_take_the_edges_fixed_address() -> None:
    """Docker hands out addresses from the bottom of the subnet. The API starts first, so without
    a separate range it took the edge's address and the edge could not start."""
    cfg = _load(*BASE, "deploy/docker-compose.prod.yml")
    pool = cfg["networks"]["edge_net"]["ipam"]["config"][0]
    edge = ip_address(cfg["services"]["edge"]["networks"]["edge_net"]["ipv4_address"])
    assert edge in ip_network(pool["subnet"])
    assert edge not in ip_network(pool["ip_range"])
    trusted = cfg["services"]["api"]["environment"]["CL_TRUSTED_PROXIES"]
    assert ip_network(trusted) == ip_network(f"{edge}/32")


def test_the_deployment_signs_in_through_a_proxy_of_its_own() -> None:
    """Google sign-in needs one outside address. The API reaches it only through a proxy that
    allows that address alone, and shares that proxy with nothing else."""
    cfg = _load(*BASE, "deploy/docker-compose.prod.yml")
    api, proxy = cfg["services"]["api"], cfg["services"]["signin-proxy"]
    assert api["environment"]["CL_SIGNIN_PROXY"] == "http://signin-proxy:4750"
    assert proxy["volumes"] == ["./proxy/signin:/etc/smokescreen:ro"]
    assert _nets(proxy) == {"signin_net", "signin_out"} and not proxy.get("ports")
    assert proxy["read_only"] is True and proxy["cap_drop"] == ["ALL"]
    for net in _nets(proxy):
        on = {n for n, svc in cfg["services"].items() if net in _nets(svc)}
        assert on == ({"api", "signin-proxy"} if net == "signin_net" else {"signin-proxy"})


def test_outside_images_are_pinned_by_digest() -> None:
    cfg = _load(*BASE, "deploy/docker-compose.prod.yml")
    for name, svc in cfg["services"].items():
        assert "build" in svc or "@sha256:" in svc["image"], name
    for path in (ROOT / "docker").glob("*.Dockerfile"):
        for line in path.read_text().splitlines():
            assert not line.startswith("FROM ") or "@sha256:" in line, f"{path.name}: {line}"
    for f in ("ci.yml", "scheduled-scan.yml"):
        text = (ROOT / ".github" / "workflows" / f).read_text()
        assert text.count("aquasecurity/trivy:") == text.count("aquasecurity/trivy:0.58.1@sha256:")


def test_worker_gets_time_to_finish_before_docker_kills_it() -> None:
    """Review REL-07: stop_grace_period must exceed the worker's own shutdown grace (60 s)."""
    svc = _load(*BASE)["services"]["worker"]
    assert int(str(svc["stop_grace_period"]).rstrip("s")) > 60


def test_worker_mounts_no_part_of_the_repository() -> None:
    """Change C: the worker's code is baked into its image. A bind mount of the repo (or any
    host directory) would expose .env and the git history to the process that holds the
    database credentials (review SEC-04)."""
    svc = _load(*BASE)["services"]["worker"]
    for vol in svc.get("volumes", []):
        source = vol.split(":", 1)[0] if isinstance(vol, str) else vol.get("source", "")
        assert not source.startswith((".", "/", "~")), f"host path mounted into worker: {vol}"
    assert svc.get("read_only") is True


def test_runner_image_copies_only_runtime_assets() -> None:
    df = (ROOT / "docker" / "runner.Dockerfile").read_text()
    copies = [ln.split()[1] for ln in df.splitlines() if ln.startswith("COPY ")]
    assert copies, "the worker code must be copied into the image"
    for src in copies:
        assert src not in {".", "./", "worker", "worker/", "docs", "deploy", ".git", ".env"}, src
        assert not src.endswith("/tests") and "tests/" not in src.replace(
            "tests/fixtures/synthetic_data.json", ""), src
    assert ".env" not in "".join(copies)


def test_g3_probe_mounts_only_its_own_directory() -> None:
    probe = _load("docker-compose.g3.yml")["services"]["probe"]
    for vol in probe.get("volumes", []):
        assert vol.startswith("./tests/g3:"), vol


def test_browser_container_is_locked_down() -> None:
    """Change B (hardening that does not depend on Chromium's own sandbox)."""
    b = _load(*BASE)["services"]["browser"]
    assert b.get("cap_drop") == ["ALL"] and not b.get("cap_add")
    assert "no-new-privileges:true" in b.get("security_opt", [])
    assert b.get("read_only") is True
    assert not b.get("privileged")
    assert b.get("pids_limit") and b.get("mem_limit") and b.get("cpus")
    assert not any(str(o).startswith("seccomp=unconfined") for o in b.get("security_opt", []))


def test_browser_runs_with_the_chromium_sandbox_and_the_reviewed_profile() -> None:
    """Review SEC-03. The profile is Playwright's published one plus two stated changes."""
    import subprocess
    import sys
    b = _load(*BASE)["services"]["browser"]
    assert b["environment"]["CL_CHROMIUM_SANDBOX"] == "1"
    assert "seccomp=./docker/browser/seccomp_profile.json" in b["security_opt"]
    assert "no-new-privileges:true" in b["security_opt"] and b["cap_drop"] == ["ALL"]
    assert not b.get("cap_add") and not b.get("privileged")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_browser_seccomp.py"),
                        "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
