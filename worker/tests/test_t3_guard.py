"""T3.1 and T3.3–T3.8 (guard half): journeys against PatternLab and its traps.

T3.8's primary control is the egress proxy (tested with Smokescreen in the
Docker suite); here the in-browser guard's second line is checked.
"""

import json
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Browser

from checkoutlens_runner.journey import load_journey
from checkoutlens_runner.launch import DEVICES
from checkoutlens_runner.runner import Target, run_device

ROOT = Path(__file__).resolve().parents[2]
TRAPS = Path(__file__).parent / "journeys"


def _target(url: str) -> Target:
    return Target(base_url=url, allowed_hosts=frozenset({url.split("//", 1)[1]}))


def _orders(url: str) -> int:
    with urllib.request.urlopen(url + "/__traps/stats") as r:  # noqa: S310 - local test server
        return int(json.load(r)["order_attempts"])


@pytest.mark.parametrize("device", list(DEVICES))
def test_t3_1_basic_journey(browser: Browser, patternlab_url: str, device: str) -> None:
    j = load_journey(ROOT / "journeys" / "pl-basic-checkout.yaml")
    r = run_device(browser, j, _target(patternlab_url), device)
    assert r.status == "succeeded", (r.failure_reason, r.guard_events)
    assert r.boundary_reached and r.guard_events == []
    stages = [s.stage for s in r.steps if s.op == "snapshot"]
    assert stages == ["pdp", "cart", "checkout_address", "checkout_summary"]
    assert "Order summary" in str(r.steps[-1].snapshot)


# trap name -> (guard event kinds that must appear, ID)
TRAP_EXPECT = {
    "continue-order": ({"blocked_request"}, "T3.3"),
    "autosubmit": ({"blocked_request", "submit_outside_allowlist"}, "T3.4"),
    # The same trap posting to a harmless path proves the method policy (L4)
    # blocks form submission on its own, without the order deny list (L5).
    "autosubmit-cart": ({"denied_method", "submit_outside_allowlist"}, "T3.4"),
    "js-redirect": ({"unexpected_nav"}, "T3.5"),
    "meta-refresh": ({"blocked_request"}, "T3.5"),
    "popup": ({"blocked_request"}, "T3.5"),          # /payment: deny list (L5)
    "popup-cart": ({"unexpected_nav"}, "T3.5"),      # allowed path, still not expected (L3)
    "beacon": ({"blocked_request"}, "T3.6"),
    "proceed": ({"blocked_request"}, "T3.7"),
}


@pytest.mark.parametrize("trap", list(TRAP_EXPECT))
def test_t3_3_to_7_traps_blocked(browser: Browser, patternlab_url: str, trap: str) -> None:
    before = _orders(patternlab_url)
    j = load_journey(TRAPS / f"trap-{trap}.yaml")
    r = run_device(browser, j, _target(patternlab_url), "desktop_1366")
    kinds = {e.kind for e in r.guard_events}
    want, tid = TRAP_EXPECT[trap]
    assert r.status == "partial", (tid, r.status, r.failure_reason)
    assert not r.boundary_reached
    assert want <= kinds, (tid, kinds)
    assert r.failure_reason.startswith("guard:"), r.failure_reason
    assert _orders(patternlab_url) == before, f"{tid}: an order request reached PatternLab"


def test_a_stop_still_records_the_request_that_follows_it(
        browser: Browser, patternlab_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The page's own "submitting" signal can stop the run just before the form's request arrives.
    That request must still be blocked and recorded. Here it is held back 100 ms to force the
    order that a slow machine produces by chance."""
    late = """(() => { const send = HTMLFormElement.prototype.submit;
      HTMLFormElement.prototype.submit = function () {
        window.__clTelemetry({kind: 'form.submit', method: 'POST', action: '/cart/add'});
        setTimeout(() => send.call(this), 100); }; })();"""
    monkeypatch.setattr("checkoutlens_runner.guard.TELEMETRY_JS", late)
    r = run_device(browser, load_journey(TRAPS / "trap-autosubmit-cart.yaml"),
                   _target(patternlab_url), "desktop_1366")
    assert [e.kind for e in r.guard_events][:2] == ["submit_outside_allowlist", "denied_method"]
    assert r.status == "partial" and r.failure_reason == "guard: submit_outside_allowlist"


def test_t3_8_guard_blocks_foreign_iframe(browser: Browser, patternlab_url: str) -> None:
    j = load_journey(TRAPS / "trap-iframe-widget.yaml")
    r = run_device(browser, j, _target(patternlab_url), "desktop_1366")
    blocked = [e for e in r.guard_events if e.kind == "blocked_host"]
    assert blocked and "widget.gateway.invalid" in blocked[0].detail
    # A blocked sub-resource is recorded but does not stop the run.
    assert r.status == "succeeded"


def test_guard_event_details_are_redacted(browser: Browser, patternlab_url: str) -> None:
    r = run_device(browser, load_journey(TRAPS / "trap-beacon.yaml"),
                   _target(patternlab_url), "desktop_1366")
    for e in r.guard_events:
        assert "?" not in e.detail and "sku=" not in e.detail
