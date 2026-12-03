"""Shared fixtures: PatternLab (test profile) on a free port, and one Chromium."""

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, sync_playwright

from checkoutlens_runner.launch import launch_browser
from patternlab.app import create_app


@pytest.fixture(scope="session")
def patternlab_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(create_app("test"), host="127.0.0.1", port=port,
                                           log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "PatternLab did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = launch_browser(p, proxy_server=None)
        yield b
        b.close()


DEV_DEVICES = ("desktop_1366", "mobile_390")


@pytest.fixture(scope="session")
def dev_runs(browser: Browser, patternlab_url: str) -> dict[tuple[str, str], Any]:
    """Every DEV scenario run once per device through the real runner (guard on).
    Shared by the Phase 4 and Phase 5 tests. Held-out scenarios are never loaded."""
    from pl_journeys import DEV_SCENARIOS, journey_for

    from checkoutlens_runner.runner import Target, run_device
    host = patternlab_url.split("//", 1)[1]
    out: dict[tuple[str, str], Any] = {}
    for scen in DEV_SCENARIOS:
        for dev in DEV_DEVICES:
            out[(scen.name, dev)] = run_device(
                browser, journey_for(scen),
                Target(base_url=f"{patternlab_url}/s/{scen.id}", allowed_hosts=frozenset({host})),
                dev)
    return out
