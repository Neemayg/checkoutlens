"""Worker test fixtures. `browser` and `patternlab_url` live in the repo-root conftest
(one Playwright session for the whole test run)."""

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser

DEV_DEVICES = ("desktop_1366", "mobile_390")


@pytest.fixture(scope="session")
def dev_artefact_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Where the dev runs' masked screenshots go (Phase 6 evidence tests read them)."""
    return tmp_path_factory.mktemp("dev-artefacts")


@pytest.fixture(scope="session")
def dev_runs(browser: Browser, patternlab_url: str,
             dev_artefact_root: Path) -> dict[tuple[str, str], Any]:
    """Every DEV scenario run once per device through the real runner (guard on),
    with masked screenshots stored under `dev_artefact_root/<scenario id>/a1/<device>/`.
    Shared by the Phase 4-6 tests. Held-out scenarios are never loaded."""
    from pl_journeys import DEV_SCENARIOS, journey_for

    from checkoutlens_runner.capture import ArtefactStore
    from checkoutlens_runner.runner import Target, run_device
    host = patternlab_url.split("//", 1)[1]
    out: dict[tuple[str, str], Any] = {}
    for scen in DEV_SCENARIOS:
        for dev in DEV_DEVICES:
            out[(scen.name, dev)] = run_device(
                browser, journey_for(scen),
                Target(base_url=f"{patternlab_url}/s/{scen.id}", allowed_hosts=frozenset({host})),
                dev, store=ArtefactStore(dev_artefact_root, scen.id, 1, dev))
    return out
