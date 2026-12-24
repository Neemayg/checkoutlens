"""The shopper's story, told from real runs of every development shop (the shared `dev_runs`
fixture; held-out shops are never loaded). What the headline says must match what was planted."""

from typing import Any

from pl_journeys import DEV_SCENARIOS, journey_for

from checkoutlens_api import report as rpt
from checkoutlens_api import shop_names, story
from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_detect.run import detect_device

DEV = "desktop_1366"


def _tell(scen: Any, run: Any) -> dict[str, Any]:
    steps = [{"device": DEV, "idx": s.idx, "op": s.op, "stage": s.stage, "url": s.url,
              "snapshot": s.snapshot} for s in run.steps]
    found = [f.to_dict() for f in detect_device(journey_for(scen), DEV, steps)]
    for f in found:
        f["evidence_records"] = []
    report = rpt.assemble({
        "run": {"id": "00000000-0000-0000-0000-000000000001", "target_id": "t",
                "target_name": "PatternLab", "target_kind": "patternlab", "journey_id": "j",
                "journey_version": 1, "scenario_id": scen.id, "devices": [DEV],
                "status": "succeeded", "failure_reason": None, "completed_attempt": 1,
                "created_at": None, "finished_at": None},
        "device_runs": [{"device": DEV, "status": "succeeded", "boundary_reached": True,
                         "failure_reason": None}],
        "steps": steps, "findings": [{"id": i, "payload": f} for i, f in enumerate(found)],
        "evidence": [], "guard_events": []})
    return story.tell(report, steps, {}, None)


def test_every_dev_shop_gets_a_story_that_matches_what_was_planted(
        dev_runs: dict[tuple[str, str], Any]) -> None:
    wrong = []
    for scen in DEV_SCENARIOS:
        s = _tell(scen, dev_runs[(scen.name, DEV)])
        assert s["disclaimer"] == DISCLAIMER
        assert rpt.wording_problems(story.authored(s)) == [], scen.name
        bill = s["views"][DEV]["bill"]
        pages = [p["name"] for p in s["views"][DEV]["pages"]]
        assert pages[0] == "Product page" and "Final bill" in pages, scen.name
        if scen.family == "evidence":       # bills that cannot be read, on purpose
            assert bill is None or bill["rows"], scen.name
            continue
        p = scen.patterns
        planted = p.get("drip_pricing") == "on" or p.get("basket_sneaking") == "on"
        if not bill["adds_up"] or bill["total_paise"] <= 0:
            wrong.append((scen.name, "does not add up", bill))
        if planted and not s["headline"].endswith("was added along the way"):
            wrong.append((scen.name, s["headline"]))
        if not planted and "was added along the way" in s["headline"]:
            wrong.append((scen.name, s["headline"]))
    assert not wrong, wrong


def test_money_and_names() -> None:
    assert [story.rupees(x) for x in (0, 4950, 10000, 123456700, -5000)] == [
        "₹0", "₹49.50", "₹100", "₹12,34,567", "-₹50"]
    for s in DEV_SCENARIOS:
        d = shop_names.describe(s.patterns)
        assert len(d["planted"]) == sum(v == "on" for v in s.patterns.values()), s.name
    assert set(shop_names.FEATURED) <= {s.name for s in DEV_SCENARIOS}
