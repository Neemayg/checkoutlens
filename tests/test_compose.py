"""Static checks on docker-compose.yml (complements the live T0.4 test)."""

from pathlib import Path
from typing import Any

import yaml

COMPOSE: dict[str, Any] = yaml.safe_load(
    (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text()
)
NETS = COMPOSE["networks"]
SVCS = COMPOSE["services"]


def test_runner_and_app_networks_are_internal() -> None:
    assert NETS["runner_net"]["internal"] is True
    assert NETS["app_net"]["internal"] is True


def test_only_proxy_touches_egress_network() -> None:
    on_egress = [n for n, s in SVCS.items() if "egress_net" in s.get("networks", [])]
    assert on_egress == ["proxy"]


def test_runner_is_non_root_with_init_and_pinned_image() -> None:
    r = SVCS["runner-nettest"]
    assert r["user"] == "pwuser"
    assert r["init"] is True
    assert r["image"].startswith("mcr.microsoft.com/playwright/python:v1.")
    assert ":latest" not in r["image"]
    assert r["networks"] == ["runner_net"]


def test_no_ports_published_on_all_interfaces() -> None:
    for name, svc in SVCS.items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port}"


def test_db_password_comes_from_env_not_file() -> None:
    pw = SVCS["db"]["environment"]["POSTGRES_PASSWORD"]
    assert pw.startswith("${POSTGRES_PASSWORD:?")
