"""Phase 5: detectors v1 on PatternLab's DEV scenarios (held-out never loaded),
both devices, scored against the ground-truth manifests. Plus the clock-limit
fixtures and wording rules.

Scoring per (scenario, device, pattern):
  present        -> an "observed" finding (any confidence)
  absent         -> no "observed" finding
  not_evaluated  -> a "not_evaluated" result
  uncertain      -> a low-confidence observation or "not evaluated"; never high/medium
"""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pl_journeys import DEV_SCENARIOS, journey_for
from playwright.sync_api import Browser

from checkoutlens_detect.findings import Finding, wording_problems
from checkoutlens_detect.run import detect_device
from checkoutlens_runner.journey import load_journey
from checkoutlens_runner.runner import DeviceResult, Target, run_device
from patternlab.scenarios import load_manifest

PATTERNS = ("drip_pricing", "basket_sneaking", "false_urgency")
DEVICES = ("desktop_1366", "mobile_390")
TRAPS = Path(__file__).parent / "journeys"


def _steps(r: DeviceResult) -> list[dict[str, Any]]:
    return [{"op": s.op, "stage": s.stage, "url": s.url, "snapshot": s.snapshot} for s in r.steps]


@pytest.fixture(scope="module")
def findings(dev_runs: dict[tuple[str, str], DeviceResult]
             ) -> dict[tuple[str, str], list[Finding]]:
    out = {}
    for scen in DEV_SCENARIOS:
        for dev in DEVICES:
            r = dev_runs[(scen.name, dev)]
            assert r.status == "succeeded" and not r.guard_events, (scen.name, dev)
            out[(scen.name, dev)] = detect_device(journey_for(scen), dev, _steps(r))
    return out


def _verdict(expectation: str, f: Finding | None) -> str:
    st = f.status if f else None
    if expectation == "present":
        ok = st == "observed"
    elif expectation == "absent":
        ok = st != "observed"
    elif expectation == "not_evaluated":
        ok = st == "not_evaluated"
    else:  # uncertain
        ok = st == "not_evaluated" or (st == "observed" and f is not None
                                       and f.confidence == "low")
    return "ok" if ok else f"wrong: expected {expectation}, got {st} " \
        f"{f.confidence if f else ''} {f.signal_ids if f else ''}"


def test_p5_detectors_against_dev_manifests(findings: dict[tuple[str, str], list[Finding]]
                                            ) -> None:
    table: Counter[tuple[str, str, str]] = Counter()
    wrong = []
    for scen in DEV_SCENARIOS:
        expected = {e.pattern: e.expectation for e in load_manifest(scen).expected}
        for dev in DEVICES:
            got = {f.pattern: f for f in findings[(scen.name, dev)]}
            for p in PATTERNS:
                v = _verdict(expected[p], got.get(p))
                table[(p, expected[p], "ok" if v == "ok" else "wrong")] += 1
                if v != "ok":
                    wrong.append(f"{scen.name}|{dev}|{p}: {v}")
    print("\nP5 detector results on dev scenarios (pattern, expectation, outcome): count")
    for k in sorted(table):
        print("  ", k, table[k])
    assert not wrong, "\n".join(wrong[:30])


def test_p5_wording_and_required_fields(findings: dict[tuple[str, str], list[Finding]]) -> None:
    all_f = [f for fs in findings.values() for f in fs]
    assert all_f
    for f in all_f:
        assert not wording_problems(f), (f.pattern, wording_problems(f))
        if f.status == "observed":
            assert f.title.endswith("observed — needs review")
            assert f.signal_ids and f.evidence and f.confidence
            assert {"what", "why", "cannot_conclude", "exceptions_checked"} <= set(f.explanation)
        else:
            assert f.reason and f.confidence is None
        if f.pattern == "false_urgency":
            assert "U4_server_expiry_not_verified" in f.limitations


def test_p5_same_result_on_both_devices(findings: dict[tuple[str, str], list[Finding]]) -> None:
    """Layouts differ by device; the conclusions must not."""
    for scen in DEV_SCENARIOS:
        a = {(f.pattern, f.status) for f in findings[(scen.name, "desktop_1366")]}
        b = {(f.pattern, f.status) for f in findings[(scen.name, "mobile_390")]}
        assert a == b, (scen.name, a, b)


def _trap_run(browser: Browser, url: str, name: str) -> tuple[DeviceResult, list[Finding]]:
    j = load_journey(TRAPS / f"trap-{name}.yaml")
    r = run_device(browser, j, Target(base_url=url,
                                      allowed_hosts=frozenset({url.split("//", 1)[1]})),
                   "desktop_1366")
    return r, detect_device(j, "desktop_1366", _steps(r))


@pytest.mark.parametrize("name", ["timer-worker", "timer-server"])
def test_p5_clock_limits(browser: Browser, patternlab_url: str, name: str) -> None:
    """Timers the page clock can't drive (Web Worker, server-polled) must come out as
    'not evaluated', never as an observation. Their fixed deadline must not read as U1."""
    r, fs = _trap_run(browser, patternlab_url, name)
    assert r.status == "succeeded" and not r.guard_events, (r.failure_reason, r.guard_events)
    probe = next(s.snapshot["timer_probe"] for s in r.steps if s.op == "new_session_probe")
    assert probe["status"] == "probed" and probe["clock"]["controlled"] is False, probe
    urg = [f for f in fs if f.pattern == "false_urgency"]
    assert len(urg) == 1 and urg[0].status == "not_evaluated", urg
    assert urg[0].reason == "clock_does_not_drive_timer"
    assert not urg[0].signal_ids


def test_p5_probe_contexts_are_guarded(browser: Browser, patternlab_url: str) -> None:
    """The probe's extra sessions run under the same request guard: a redirect to an
    order-confirmation path that happens only in the probe's fresh session is blocked
    there and stops the device run."""
    r, _ = _trap_run(browser, patternlab_url, "probe-guard")
    assert r.status == "partial" and r.failure_reason.startswith("guard:"), r.failure_reason
    assert any(e.kind == "blocked_request" and "/checkout/confirm" in e.detail
               for e in r.guard_events), r.guard_events
