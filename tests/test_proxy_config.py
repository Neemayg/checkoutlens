"""Static checks on the egress proxy configuration (Smokescreen, Phase 3).
The live behaviour is tested by scripts/g3_docker_tests.sh (T3.8-T3.16)."""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_DENY = {"0.0.0.0/8", "100.64.0.0/10", "192.0.0.0/24", "198.18.0.0/15", "240.0.0.0/4"}


def _y(path: str) -> Any:
    return yaml.safe_load((ROOT / path).read_text())


def test_proxy_is_smokescreen_with_prod_profile_by_default() -> None:
    svc = _y("docker-compose.yml")["services"]["proxy"]
    assert svc["image"].startswith("ghcr.io/stripe/smokescreen:v1.0.1@sha256:")
    assert ":latest" not in svc["image"]
    assert svc["volumes"] == ["./proxy/prod:/etc/smokescreen:ro"]
    assert svc["read_only"] is True and svc["cap_drop"] == ["ALL"]
    assert "/etc/smokescreen/acl.yaml" in svc["command"]


def test_every_profile_enforces_and_denies_extra_ranges() -> None:
    for prof in ("prod", "dev", "test"):
        cfg, acl = _y(f"proxy/{prof}/config.yaml"), _y(f"proxy/{prof}/acl.yaml")
        assert cfg["allow_missing_role"] is True
        assert REQUIRED_DENY <= set(cfg["deny_ranges"]), prof
        assert "unsafe_allow_private_ranges" not in cfg and "allow_ranges" not in cfg
        assert acl["default"]["action"] == "enforce", prof
        assert acl["services"] == [], prof
        assert "metadata.google.internal" in acl["global_deny_list"]


def test_prod_allows_nothing_and_has_no_ip_exception() -> None:
    assert _y("proxy/prod/acl.yaml")["default"]["allowed_domains"] == []
    assert "unsafe_ip_filter_bypassed_domains" not in _y("proxy/prod/config.yaml")


def test_only_patternlab_bypasses_ip_checks_outside_prod() -> None:
    for prof in ("dev", "test"):
        assert _y(f"proxy/{prof}/config.yaml")["unsafe_ip_filter_bypassed_domains"] == [
            "patternlab"]
    assert _y("proxy/dev/acl.yaml")["default"]["allowed_domains"] == ["patternlab"]
    assert "resolver_addresses" not in _y("proxy/dev/config.yaml")


def test_g3_stack_isolation() -> None:
    g3 = _y("docker-compose.g3.yml")
    assert g3["networks"]["lab_net"]["internal"] is True
    assert g3["services"]["probe"]["networks"] == ["runner_net"]
    assert "egress_net" not in g3["services"]["proxy-prod"]["networks"]
    for name in ("patternlab", "canary", "fakedns"):
        assert list(g3["services"][name]["networks"]) == ["lab_net"], name
    for name, svc in g3["services"].items():
        assert "ports" not in svc, f"{name} publishes ports"
        assert svc.get("profiles") == ["g3"], name


def test_smokescreen_pinned_by_digest_everywhere() -> None:
    for f in ("docker-compose.yml", "docker-compose.g3.yml"):
        for name, svc in _y(f)["services"].items():
            if "smokescreen" in str(svc.get("image", "")):
                assert "@sha256:" in svc["image"], f"{f}:{name}"


def test_the_sign_in_route_reaches_google_and_nothing_else() -> None:
    cfg, acl = _y("proxy/signin/config.yaml"), _y("proxy/signin/acl.yaml")
    assert cfg["allow_missing_role"] is True and REQUIRED_DENY <= set(cfg["deny_ranges"])
    assert not [k for k in cfg if k.startswith("unsafe") or k == "allow_ranges"]
    assert acl["default"]["action"] == "enforce" and acl["services"] == []
    assert acl["default"]["allowed_domains"] == ["oauth2.googleapis.com"]
