"""Test scripts end by wiping their Docker storage. They must never share the demo's, which holds
a person's saved checks and bills. Each one runs under its own Compose project name."""

import re

import yaml

from test_stack_topology import ROOT

DEMO = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["name"]
WIPES = re.compile(r"\bdown\b[^\n]*(?:\s-v\b|--volumes)")
SETS = re.compile(r"^\s*export COMPOSE_PROJECT_NAME=(\S+)$", re.MULTILINE)


def test_every_script_that_wipes_storage_has_its_own() -> None:
    names: list[str] = []
    scripts = [*(ROOT / "scripts").glob("*.sh"), *ROOT.glob("*.sh")]
    for f in sorted(scripts):
        text = f.read_text()
        first = WIPES.search(text)
        if first is None:
            continue
        own = SETS.search(text)
        assert own, f"{f.name} wipes Docker storage under the demo's name"
        assert own.start() < first.start(), f"{f.name} names its storage too late"
        assert own.start() > text.find(". ./.env"), f"{f.name}: .env could change the name back"
        names.append(own.group(1))
    assert len(names) >= 4 and DEMO not in names
    assert len(set(names)) == len(names), names


def test_the_demo_command_never_wipes_and_keeps_its_name() -> None:
    text = (ROOT / "scripts" / "demo.sh").read_text()
    assert not WIPES.search(text) and "COMPOSE_PROJECT_NAME" not in text
