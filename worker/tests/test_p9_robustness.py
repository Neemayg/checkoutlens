"""Phase 10 robustness: detectors on damaged page extracts, and the v2 dev sweep.

Damaged input must never crash the audit and never produce a finding with a missing
or banned wording; a detector that does fail is reported as "not evaluated"."""

import copy
import random
from collections import Counter
from typing import Any

from pl_journeys import DEV_SCENARIOS, cancellation_journey_for, journey_for
from playwright.sync_api import Browser

from checkoutlens_detect import run as detect_run
from checkoutlens_detect.findings import wording_problems
from checkoutlens_detect.run import detect_device
from checkoutlens_eval.harness import patternlab_history, score
from checkoutlens_runner.runner import DeviceResult, Target, run_device
from patternlab.scenarios import load_manifest

DEVICE = "desktop_1366"
V2 = ("confirm_shaming", "false_discount", "forced_action", "subscription_trap")


def _steps(r: DeviceResult, offset: int = 0) -> list[dict[str, Any]]:
    return [{"idx": s.idx + offset, "op": s.op, "stage": s.stage, "url": s.url,
             "snapshot": s.snapshot} for s in r.steps]


def _damage(obj: Any, rng: random.Random, rate: float) -> Any:
    """A deep copy with keys dropped, values nulled, lists truncated and types swapped."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            r = rng.random()
            if r < rate / 3:
                continue
            out[k] = None if r < 2 * rate / 3 else (
                "" if r < rate else _damage(v, rng, rate))
        return out
    if isinstance(obj, list):
        keep = [_damage(v, rng, rate) for v in obj if rng.random() > rate / 2]
        return keep[: max(0, len(keep) - (1 if rng.random() < rate else 0))]
    return obj


def test_detectors_survive_damaged_snapshots(dev_runs: dict[tuple[str, str], DeviceResult]) -> None:
    rng = random.Random(20261212)  # noqa: S311 - reproducible test damage
    checked = 0
    for scen in DEV_SCENARIOS[::5]:
        base = _steps(dev_runs[(scen.name, DEVICE)])
        j = journey_for(scen)
        for rate in (0.05, 0.2, 0.5):
            steps = copy.deepcopy(base)
            for st in steps:
                if st["snapshot"] is not None:
                    st["snapshot"] = _damage(st["snapshot"], rng, rate)
            for f in detect_device(j, DEVICE, steps):
                checked += 1
                assert f.status in ("observed", "not_evaluated")
                assert wording_problems(f) == [], (scen.name, f.pattern)
                if f.status == "observed":
                    assert f.explanation and f.signal_ids
    assert checked > 0


def test_a_failing_detector_is_reported_not_evaluated_and_others_still_run(
        monkeypatch: Any, dev_runs: dict[tuple[str, str], DeviceResult]) -> None:
    scen = next(s for s in DEV_SCENARIOS if s.name == "base/drip_pricing-on")

    def boom(*_: Any, **__: Any) -> None:
        raise ValueError("secret detail that must not be copied")
    monkeypatch.setattr(detect_run.forced_action, "detect", boom)
    found = {f.pattern: f for f in detect_device(journey_for(scen), DEVICE,
                                                 _steps(dev_runs[(scen.name, DEVICE)]))}
    assert found["forced_action"].status == "not_evaluated"
    assert found["forced_action"].reason == "detector_error"
    assert "ValueError" in str(found["forced_action"].explanation)
    assert "secret detail" not in str(found["forced_action"].to_dict())
    assert found["drip_pricing"].status == "observed"


def test_v2_patterns_on_every_dev_scenario(browser: Browser, patternlab_url: str,
                                           dev_runs: dict[tuple[str, str], DeviceResult]) -> None:
    """Regression guard for the four v2 patterns against the ground-truth manifests
    (dev split only): no false positive and no miss, on both devices."""
    host = patternlab_url.split("//", 1)[1]
    outcomes: Counter[tuple[str, str]] = Counter()
    wrong: list[tuple[str, str, str, str]] = []
    for scen in DEV_SCENARIOS:
        expected = {e.pattern: e.expectation for e in load_manifest(scen).expected}
        histories = {sku: h for sku in ("pl-backpack-01", "pl-notebook-01")
                     if (h := patternlab_history(patternlab_url, scen, sku)) is not None}
        cj = cancellation_journey_for(scen)
        for dev in ("desktop_1366", "mobile_390"):
            steps = _steps(dev_runs[(scen.name, dev)])
            if cj is not None:
                ar = run_device(browser, cj, Target(base_url=f"{patternlab_url}/s/{scen.id}",
                                                    allowed_hosts=frozenset({host})), dev)
                assert ar.status == "succeeded" and not ar.guard_events, (scen.name, dev)
                steps += _steps(ar, offset=1000)
            got = {f.pattern: f for f in detect_device(journey_for(scen), dev, steps, histories)}
            for pat in V2:
                f = got.get(pat)
                _, outcome = score(expected[pat], f, True)
                outcomes[(pat, outcome)] += 1
                if outcome in ("FP", "FN", "ne_unsupported", "ne_missed", "uncertain_other"):
                    wrong.append((scen.name, dev, pat, outcome))
                if f is not None:
                    assert wording_problems(f) == [], (scen.name, pat)
    assert wrong == [], wrong
    for pat in V2:
        assert outcomes[(pat, "TP")] >= 4, (pat, outcomes)
