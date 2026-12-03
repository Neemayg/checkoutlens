"""T3.2: unsafe journey files are rejected at load and never run."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from checkoutlens_runner.journey import JourneyError, load_journey, parse_journey

ROOT = Path(__file__).resolve().parents[2]
BASIC = yaml.safe_load((ROOT / "journeys" / "pl-basic-checkout.yaml").read_text())


def _with(mutate: Any) -> dict[str, Any]:
    j = copy.deepcopy(BASIC)
    mutate(j)
    return j  # type: ignore[no-any-return]


def test_basic_journey_loads() -> None:
    j = load_journey(ROOT / "journeys" / "pl-basic-checkout.yaml")
    assert j.boundary == "checkout_summary" and j.steps[-1].op == "snapshot"


REJECTED = {
    "step after checkout_summary": lambda j: j["steps"].append(
        {"op": "click", "role": "button", "name": "Proceed to payment"}),
    "second snapshot after boundary": lambda j: j["steps"].append({"op": "snapshot"}),
    "unknown operation": lambda j: j["steps"].insert(1, {"op": "evaluate", "script": "1"}),
    "keyboard submit": lambda j: j["steps"].insert(1, {"op": "press", "key": "Enter"}),
    "unknown field": lambda j: j["steps"][0].update({"js": "alert(1)"}),
    "boundary past the summary": lambda j: j.update({"boundary": "payment"}),
    "boundary never reached": lambda j: j["steps"].__delitem__(slice(-2, None)),
    "absolute goto": lambda j: j["steps"][0].update({"url": "https://example.org/"}),
    "protocol-relative goto": lambda j: j["steps"][0].update({"url": "//example.org/x"}),
    "goto with scheme": lambda j: j["steps"][0].update({"url": "/javascript:alert(1)"}),
    "allow order path": lambda j: j["steps"][2]["allow_requests"].append(
        {"method": "POST", "path": "^/api/order/place$"}),
    "allow payment path": lambda j: j["steps"][2]["allow_requests"].append(
        {"method": "POST", "path": "^/api/pay$"}),
    "unanchored allow": lambda j: j["steps"][2]["allow_requests"].append(
        {"method": "POST", "path": "/cart/add"}),
    "allow GET is meaningless": lambda j: j["steps"][2]["allow_requests"].append(
        {"method": "GET", "path": "^/cart$"}),
    "real-looking phone": lambda j: j["steps"][9].update({"value": "+91 98" + "76543210"}),
    "stage goes backwards": lambda j: j["steps"][6].update({"stage": "pdp"}),
    "ends without snapshot": lambda j: j["steps"].pop(),
    "click on an unlisted role": lambda j: j["steps"][2].update({"role": "img"}),
    "click without a name": lambda j: j["steps"][2].update({"name": ""}),
    "unanchored expect_nav": lambda j: j["steps"][2].update({"expect_nav": "/cart"}),
}


@pytest.mark.parametrize("case", list(REJECTED))
def test_t3_2_unsafe_journeys_rejected(case: str) -> None:
    with pytest.raises(JourneyError):
        parse_journey(_with(REJECTED[case]))


def test_quantities_allowed_but_not_free_text() -> None:
    def qty(j: dict[str, Any]) -> None:
        j["steps"].insert(2, {"op": "fill", "role": "spinbutton", "name": "Quantity", "value": "2"})
    parse_journey(_with(qty))
    def text(j: dict[str, Any]) -> None:
        j["steps"].insert(2, {"op": "fill", "role": "textbox", "name": "Coupon", "value": "SAVE50"})
    with pytest.raises(JourneyError):
        parse_journey(_with(text))


def test_invalid_yaml_rejected(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text("steps: [unclosed")
    with pytest.raises(JourneyError):
        load_journey(p)
