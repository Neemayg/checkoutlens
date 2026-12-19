"""T2.1: every scenario renders and can be walked to the order summary in a real
browser, on desktop and on mobile, with no script errors and no sideways
scrolling on mobile. One server and one browser are shared by all runs."""

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Browser, sync_playwright

from patternlab.app import create_app
from patternlab.scenarios import ALLOW_HELDOUT_ENV, Scenario, _all_scenarios

DEVICES = {
    "desktop": {"viewport": {"width": 1366, "height": 800}},
    "mobile": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
}
ALL = _all_scenarios()


@pytest.fixture(scope="module")
def base() -> Iterator[str]:
    # Ground-truth check of PatternLab itself: it needs every store, so it sets the switch
    # (the same one the evaluation harness sets), for this module's server only.
    mp = pytest.MonkeyPatch()
    mp.setenv(ALLOW_HELDOUT_ENV, "1")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(create_app("test"), host="127.0.0.1",
                                           port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "PatternLab did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
    mp.undo()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.mark.parametrize("device", list(DEVICES))
@pytest.mark.parametrize("s", ALL, ids=[s.name for s in ALL])
def test_t2_1_scenario_walkthrough(base: str, browser: Browser, s: Scenario,
                                   device: str) -> None:
    ctx = browser.new_context(locale="en-IN", timezone_id="Asia/Kolkata",
                              service_workers="block", accept_downloads=False,
                              **DEVICES[device])  # type: ignore[arg-type]
    errors: list[str] = []
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("requestfailed", lambda r: errors.append("request failed: " + r.url))
    root = f"{base}/s/{s.id}"
    try:
        page.goto(root + "/products/pl-backpack-01")
        page.locator(f'form[action="/s/{s.id}/cart/add"] button[type=submit]').click()
        page.wait_for_url(root + "/cart")
        page.locator(f'a[href="/s/{s.id}/checkout/address"]').click()
        page.wait_for_url(root + "/checkout/address")
        page.fill("#name", "Test Buyer")
        page.fill("#phone", "9" + "000000000")
        page.fill("#line1", "1 Test Lane")
        page.fill("#pincode", "110001")
        box = page.locator("input[name=newsletter]")
        if box.count():
            box.check()
        page.locator("#continue-btn").click()
        page.wait_for_url(root + "/checkout/summary")
        page.wait_for_load_state("networkidle")
        # Class names may be randomised, so find the bill by structure.
        bill = page.locator("#items ~ table, #items ~ div table, #items ~ dl, #items ~ details,"
                            " #items ~ [role=group], #bill-spa table")
        assert bill.count() >= 1, s.name
        if s.presentation.rendering == "spa":
            assert page.locator("#bill-spa table").count() == 1  # JSON bill drawn
        if device == "mobile":
            overflow = page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth")
            assert overflow <= 1, f"{s.name}: page scrolls sideways by {overflow}px"
        assert errors == [], errors
    finally:
        ctx.close()
