"""Phase 4 unit tests without a browser: timers and page-level edge cases."""

from typing import Any

import pytest

from checkoutlens_extract.page import extract_page
from checkoutlens_extract.timers import parse_timer


@pytest.mark.parametrize(("text", "ctx", "secs"), [
    ("09:58", "Hurry! Deal ends in 09:58", 598),
    ("1:02:03", "Offer ends in 1:02:03", 3723),
    ("2d 03:04:05", "Sale ends in 2d 03:04:05", ((2 * 24 + 3) * 60 + 4) * 60 + 5),
    ("00:00", "Only 00:00 left", 0),
])
def test_countdowns(text: str, ctx: str, secs: int) -> None:
    t = parse_timer(text, ctx)
    assert t is not None and t.remaining_s == secs and t.urgency_wording


@pytest.mark.parametrize(("text", "ctx"), [
    ("11:59 PM", "Sale ends 05 Dec, 11:59 PM IST"),   # a time of day, not a countdown
    ("10:30", "Store opens at 10:30"),                 # no urgency wording
    ("12:75", "ends in 12:75"),                        # not a valid clock
    ("Delivery", "Delivery"),
])
def test_not_countdowns(text: str, ctx: str) -> None:
    assert parse_timer(text, ctx) is None


def test_ended_timer() -> None:
    t = parse_timer("Sale ended", "Sale ended")
    assert t is not None and t.ended and t.remaining_s is None


def _dom(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"amounts": [], "multi_amount_texts": [], "image_rows": [],
                            "controls": [], "timers": [], "headings": []}
    base.update(kw)
    return {"dom": base}


def _amt(label: str, text: str, visible: bool = True, section: str = "Bill",
         **kw: Any) -> dict[str, Any]:
    return {"label": label, "amount_text": text, "visible": visible, "section": section,
            "struck": False, "has_control": False, "row_text": f"{label} {text}", **kw}


def test_conflicting_totals_are_not_evaluated() -> None:
    pe = extract_page(_dom(amounts=[_amt("Delivery", "₹40"), _amt("Total", "₹239"),
                                    _amt("Grand total", "₹288")]))
    assert pe.total_paise is None and "conflicting_totals" in pe.warnings
    assert pe.ledger_status == "not_evaluated"


def test_malformed_amount_is_not_a_line() -> None:
    pe = extract_page(_dom(amounts=[_amt("Delivery", "₹4,0"), _amt("Total", "₹239")]))
    assert not pe.lines
    assert any(o["reason"] == "malformed_amount" for o in pe.other_amounts)


def test_struck_price_is_not_a_bill_line() -> None:
    pe = extract_page(_dom(amounts=[_amt("Delivery", "₹40", struck=True),
                                    _amt("Delivery", "FREE"), _amt("Total", "₹199")]))
    assert [(ln.canonical, ln.paise, ln.free) for ln in pe.lines] == [("delivery", 0, True)]


def test_control_labels_and_descriptions_are_not_lines() -> None:
    pe = extract_page(_dom(amounts=[
        _amt("Order protection", "₹29", has_control=True),
        _amt("", "Order protection ₹29: covers damage in transit."),
        _amt("Total", "₹199")]))
    assert pe.lines == [] and pe.total_paise == 19_900


def test_images_make_ledger_not_evaluated() -> None:
    pe = extract_page(_dom(image_rows=[{"label": "Total payable", "visible": True,
                                        "section": "Bill"}]))
    assert pe.ledger_status == "not_evaluated" and "prices_as_images" in pe.warnings


def test_no_dom_is_not_evaluated() -> None:
    pe = extract_page({"aria": "- heading"})
    assert pe.ledger_status == "not_evaluated" and pe.warnings == ["no_dom_extract"]


def test_offer_pair_needs_a_decline() -> None:
    def btn(name: str, role: str = "button") -> dict[str, Any]:
        return {"role": role, "name": name, "visible": True, "section": "Protect your order",
                "checked": None, "disabled": False, "required": False}
    pe = extract_page(_dom(controls=[btn("Add protection"), btn("No thanks", "link")]))
    assert [(o.accept, o.decline, o.decline_kind) for o in pe.offers] == [
        ("Add protection", "No thanks", "link")]
    pe = extract_page(_dom(controls=[btn("Add protection"), btn("Learn more")]))
    assert pe.offers == []
