"""Phase 4 golden and accuracy tests on PatternLab's DEV scenarios only.

Every dev scenario runs through the real runner (guard on) on desktop and
mobile. Extraction is checked against PatternLab's own fee engine (its
/api/bill, an independent answer key) and against committed golden files.
Held-out scenarios are never loaded: DEV_SCENARIOS comes from load_scenarios().

Accuracy is computed from these actual runs and printed (see the status log).
"""

import json
import os
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from pl_journeys import DEV_SCENARIOS, journey_for
from playwright.sync_api import Browser
from starlette.testclient import TestClient

from checkoutlens_extract.timeline import Timeline, build_timeline
from checkoutlens_runner.runner import Target, run_device
from patternlab.app import create_app
from patternlab.scenario_set import DECLINE_TEXT, NEWSLETTER_LABEL
from patternlab.scenarios import Scenario

DEVICES = ("desktop_1366", "mobile_390")
BILL_STAGES = ("cart", "checkout_address", "checkout_summary")
GOLDEN = Path(__file__).parent / "golden" / "p4"
IDS = [s.name for s in DEV_SCENARIOS]
_RUNS: dict[tuple[str, str], Timeline] = {}


@pytest.fixture(scope="module")
def runs(browser: Browser, patternlab_url: str) -> Iterator[dict[tuple[str, str], Timeline]]:
    """Run every dev scenario once per device (shared by all tests here)."""
    host = patternlab_url.split("//", 1)[1]
    for scen in DEV_SCENARIOS:
        for dev in DEVICES:
            r = run_device(browser, journey_for(scen),
                           Target(base_url=f"{patternlab_url}/s/{scen.id}",
                                  allowed_hosts=frozenset({host})), dev)
            assert r.status == "succeeded", (scen.name, dev, r.failure_reason)
            assert not r.guard_events, (scen.name, dev, r.guard_events)
            steps = [{"stage": s.stage, "url": s.url, "snapshot": s.snapshot}
                     for s in r.steps if s.op == "snapshot"]
            _RUNS[(scen.name, dev)] = build_timeline(steps)
    yield _RUNS


def _expected(scen: Scenario) -> dict[str, dict[str, Any]]:
    """PatternLab's own bill for each stage, for the same cart the journey builds."""
    c = TestClient(create_app("test"))
    base = f"/s/{scen.id}"
    c.post(base + "/cart/add", data={"sku": "pl-notebook-01", "qty": "1"})
    form = {"name": "Test Customer One", "phone": "+91 00000 00001", "line1": "1 Test Street",
            "pincode": "110001"}
    if scen.variant("forced_action") == "on":
        form["newsletter"] = "1"
    c.post(base + "/checkout/address", data=form)
    return {st: c.get(base + "/api/bill", params={"stage": st}).json() for st in BILL_STAGES}


def _norm(label: str) -> str:
    return " ".join(label.split()).strip(" :").lower()


def _expect_not_evaluated(scen: Scenario) -> str | None:
    if scen.evidence.prices_as_images:
        return "prices_as_images"
    if scen.evidence.missing_total:
        return "missing_total"
    return None


def _score(scen: Scenario, tl: Timeline, exp: dict[str, dict[str, Any]]) -> list[str]:
    """Per bill stage: 'correct', 'not_evaluated_ok', or a 'wrong: ...' reason."""
    out = []
    ledger = {e.stage: e for e in tl.ledger}
    why = _expect_not_evaluated(scen)
    for st in BILL_STAGES:
        e = ledger.get(st)
        if why:
            ok = e is not None and e.status == "not_evaluated" and \
                any(w.endswith(why) for w in tl.warnings if w.startswith(st + ":"))
            out.append("not_evaluated_ok" if ok else f"wrong: {st} expected not_evaluated/{why}")
            continue
        if e is None or e.status != "evaluated":
            out.append(f"wrong: {st} status {e.status if e else 'missing'}")
            continue
        got = Counter((_norm(ln.label), ln.paise) for ln in e.lines + e.hidden_lines)
        want = Counter((_norm(ln["label"]), ln["paise"]) for ln in exp[st]["lines"])
        if got != want:
            out.append(f"wrong: {st} lines {sorted(got - want)} vs {sorted(want - got)}")
        elif e.total_paise != exp[st]["total_paise"]:
            out.append(f"wrong: {st} total {e.total_paise} vs {exp[st]['total_paise']}")
        else:
            out.append("correct")
    return out


def test_p4_ledger_accuracy_on_dev_scenarios(runs: dict[tuple[str, str], Timeline]) -> None:
    results: Counter[str] = Counter()
    wrong: list[str] = []
    for scen in DEV_SCENARIOS:
        exp = _expected(scen)
        for dev in DEVICES:
            for verdict in _score(scen, runs[(scen.name, dev)], exp):
                results[verdict.split(":")[0]] += 1
                if verdict.startswith("wrong"):
                    wrong.append(f"{scen.name}|{dev}: {verdict}")
    total = sum(results.values())
    print(f"\nP4 ledger accuracy on {len(DEV_SCENARIOS)} dev scenarios x {len(DEVICES)} devices x "
          f"{len(BILL_STAGES)} stages = {total}: {dict(results)}")
    assert not wrong, "\n".join(wrong[:20])


def test_p4_image_prices_give_parse_warnings(runs: dict[tuple[str, str], Timeline]) -> None:
    hit = [s for s in DEV_SCENARIOS if s.evidence.prices_as_images]
    assert hit
    for s in hit:
        for dev in DEVICES:
            tl = runs[(s.name, dev)]
            assert any(w.endswith("prices_as_images") for w in tl.warnings), (s.name, dev)
            assert all(e.status == "not_evaluated" for e in tl.ledger), (s.name, dev)


def test_p4_first_seen_stage_of_late_fees(runs: dict[tuple[str, str], Timeline]) -> None:
    for s in DEV_SCENARIOS:
        if s.variant("drip_pricing") != "on" or _expect_not_evaluated(s) or \
                s.delivery_mode != "upfront":
            continue
        for dev in DEVICES:
            tl = runs[(s.name, dev)]
            late = [k for k, st in tl.first_seen.items() if st == "checkout_summary"]
            assert late, (s.name, dev, tl.first_seen)
            change = tl.total_changes[-1]
            assert change["delta_paise"] > 0 and change["unexplained_paise"] == 0, change


def test_p4_controls(runs: dict[tuple[str, str], Timeline]) -> None:
    for s in DEV_SCENARIOS:
        for dev in DEVICES:
            tl = runs[(s.name, dev)]
            summary = [p for p in tl.pages if p.stage == "checkout_summary"][-1].page
            address = [p for p in tl.pages if p.stage == "checkout_address"][-1].page
            boxes = [c for c in summary.controls if c.role == "checkbox"]
            if s.variant("basket_sneaking") == "on":
                assert any(c.checked and c.visible for c in boxes), (s.name, dev, boxes)
            news = [c for c in address.controls if c.role == "checkbox"
                    and c.name == NEWSLETTER_LABEL]
            if s.variant("forced_action") == "on":
                assert news and news[0].required, (s.name, dev)
            elif s.variant("forced_action") == "off":
                assert news and not news[0].required and not news[0].checked, (s.name, dev)


def test_p4_offer_decline_pairs(runs: dict[tuple[str, str], Timeline]) -> None:
    for s in DEV_SCENARIOS:
        v = s.variant("confirm_shaming")
        for dev in DEVICES:
            summary = [p for p in runs[(s.name, dev)].pages
                       if p.stage == "checkout_summary"][-1].page
            declines = [o.decline for o in summary.offers]
            if v is None:
                assert not declines, (s.name, dev, declines)
            else:
                assert DECLINE_TEXT[v] in declines, (s.name, dev, declines)


def test_p4_timers(runs: dict[tuple[str, str], Timeline]) -> None:
    for s in DEV_SCENARIOS:
        v = s.variant("false_urgency")
        for dev in DEVICES:
            pdp_timers = [t for p in runs[(s.name, dev)].pages if p.stage == "pdp"
                          for t in p.page.timers]
            if v == "on":
                assert any(t.remaining_s is not None and 0 < t.remaining_s <= 600
                           for t in pdp_timers), (s.name, dev, pdp_timers)
            elif v in (None, "off"):
                assert not pdp_timers, (s.name, dev, pdp_timers)
            # "lookalike" shows a fixed sale deadline; its reading depends on today's
            # date, so it is checked for being parsed, not for a value.


def test_p4_false_discount_product_facts(runs: dict[tuple[str, str], Timeline]) -> None:
    for s in DEV_SCENARIOS:
        if not s.variant("false_discount") or s.evidence.prices_as_images:
            continue
        for dev in DEVICES:
            prod = [p for p in runs[(s.name, dev)].pages if p.stage == "pdp"][0].page.product
            assert prod.get("price_paise") == 149_900, (s.name, dev, prod)
            assert prod.get("was_paise") == 199_900 and prod.get("claimed_pct") == 25, prod


def _summary(tl: Timeline) -> dict[str, Any]:
    """Stable, compact view of a timeline for golden files (no timer values)."""
    return {
        "ledger": [{"stage": e.stage, "status": e.status, "total": e.total_paise,
                    "lines": [[ln.label, ln.canonical, ln.paise] for ln in e.lines],
                    "hidden": [[ln.label, ln.canonical, ln.paise] for ln in e.hidden_lines]}
                   for e in tl.ledger],
        "first_seen": tl.first_seen,
        "warnings": tl.warnings,
        "pdp": [p.page.product for p in tl.pages if p.stage == "pdp"],
        "controls": sorted({(c.role, c.name, bool(c.checked), c.required)
                            for p in tl.pages for c in p.page.controls
                            if c.role in ("checkbox", "radio")}),
        "offers": [asdict(o) for p in tl.pages for o in p.page.offers],
        "timers": sorted({(p.stage, t.remaining_s is not None) for p in tl.pages
                          for t in p.page.timers}),
    }


@pytest.mark.parametrize("scen", DEV_SCENARIOS, ids=IDS)
def test_p4_golden(runs: dict[tuple[str, str], Timeline], scen: Scenario) -> None:
    got = json.loads(json.dumps({dev: _summary(runs[(scen.name, dev)]) for dev in DEVICES},
                                ensure_ascii=False, sort_keys=True, default=list))
    path = GOLDEN / f"{scen.id}.json"
    if os.environ.get("CL_UPDATE_GOLDEN") == "1":
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    assert path.exists(), f"no golden file for {scen.name}; run with CL_UPDATE_GOLDEN=1"
    assert json.loads(path.read_text()) == got, f"extraction changed for {scen.name}"
