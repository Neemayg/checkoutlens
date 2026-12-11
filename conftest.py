"""Repository-wide fixtures and hooks.

Fixtures: `patternlab_url` (PatternLab, test profile, on a free port) and `browser`
(one Chromium for the whole run: sync Playwright cannot be started twice at once,
so worker, API and evaluation tests all share this one).

Hook: on GitHub Actions, report each failing test as a
workflow annotation, which can be read without access to the raw logs. Test
data is synthetic, so messages carry no personal data or secrets."""

import os
import socket
import sys
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Browser, sync_playwright

from checkoutlens_runner.launch import launch_browser
from patternlab.app import create_app


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or not report.failed:
        return
    longrepr = str(report.longrepr)
    lines = [ln for ln in longrepr.splitlines() if ln.startswith("E ")][:12]
    detail = "\n".join(lines) or longrepr[-1500:]
    message = _escape(f"{report.nodeid}\n{detail[:3000]}")
    sys.__stdout__.write(f"\n::error title=pytest {report.when} failed::{message}\n")
    sys.__stdout__.flush()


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
        if time.monotonic() > deadline:
            raise RuntimeError("PatternLab did not start")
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
