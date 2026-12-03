"""Phase 5 unit tests: detector edge cases and false-positive handling on small,
synthetic page extracts (no browser). Each test isolates one rule."""

from typing import Any

from checkoutlens_detect import basket, drip, urgency
from checkoutlens_detect.findings import Finding, wording_problems
from checkoutlens_extract.timeline import Timeline, build_timeline


def amt(label: str, text: str, section: str = "Bill", visible: bool = True,
        **kw: Any) -> dict[str, Any]:
    return {"label": label, "amount_text": text, "visible": visible, "section": section,
            "struck": False, "has_control": False, "row_text": f"{label} {text}", **kw}


def page(stage: str, amounts: list[dict[str, Any]] | None = None, multi: list[str] | None = None,
         fee_texts: list[dict[str, Any]] | None = None,
         controls: list[dict[str, Any]] | None = None,
         image_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"stage": stage, "url": f"http://shop.test/{stage}", "snapshot": {"dom": {
        "amounts": amounts or [], "image_rows": image_rows or [], "controls": controls or [],
        "timers": [], "headings": [],
        "multi_amount_texts": [{"text": t, "visible": True} for t in (multi or [])],
        "fee_texts": fee_texts or []}}}


ITEM = amt("Notebook × 1", "₹199")


def bill(*extra: dict[str, Any], total: int) -> list[dict[str, Any]]:
    return [ITEM, *extra, amt("Total payable", f"₹{total}")]


def tl(*pages: dict[str, Any]) -> Timeline:
    return build_timeline(list(pages))


PDP = page("pdp", [amt("", "₹199", section="Notebook")])


# ---------------- drip pricing ----------------

def test_drip_late_fee_without_disclosure_is_observed_high() -> None:
    f = drip.detect(tl(PDP, page("cart", bill(total=199)),
                       page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248))),
                    "d")
    assert f and f.status == "observed" and f.confidence == "high"
    assert f.signal_ids == ["D1_late_mandatory_line"] and f.stage == "checkout_summary"


def test_drip_explicit_earlier_disclosure_suppresses() -> None:
    pdp = page("pdp", [amt("", "₹199", section="Notebook")],
               multi=["A handling fee of ₹49 applies, added at checkout. Delivery ₹40."])
    f = drip.detect(tl(pdp, page("cart", bill(total=199)),
                       page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248))),
                    "d")
    assert f is None


def test_drip_disclosure_with_a_different_amount_is_not_explicit() -> None:
    pdp = page("pdp", multi=["Handling fee ₹19 on small orders, free over ₹499."])
    f = drip.detect(tl(pdp, page("cart", bill(total=199)),
                       page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248))),
                    "d")
    assert f and f.confidence == "low" and "disclosure_vague" in f.limitations


def test_drip_vague_and_hidden_mentions_give_low_confidence() -> None:
    vague = page("cart", bill(total=199),
                 fee_texts=[{"text": "Delivery charges depend on your pincode", "visible": True}])
    f = drip.detect(tl(PDP, vague, page("checkout_summary", bill(amt("Delivery", "₹40"),
                                                                 total=239))), "d")
    assert f and f.confidence == "low" and "disclosure_vague" in f.limitations
    hidden = page("cart", bill(total=199),
                  fee_texts=[{"text": "Delivery ₹40 is added at checkout", "visible": False}])
    f = drip.detect(tl(PDP, hidden, page("checkout_summary", bill(amt("Delivery", "₹40"),
                                                                  total=239))), "d")
    assert f and f.confidence == "low"
    assert any("hidden" in t for t in f.signal["late_lines"][0]["earlier_texts"])


def test_drip_no_other_fees_statement_is_recorded() -> None:
    pdp = page("pdp", multi=["Prices include GST. No other fees. Delivery ₹40, free over ₹499."])
    f = drip.detect(tl(pdp, page("cart", bill(total=199)),
                       page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248))),
                    "d")
    assert f and "D3_contradicts_no_other_fees" in f.signal_ids


def test_drip_ignores_addons_free_lines_and_items() -> None:
    f = drip.detect(tl(PDP, page("cart", bill(total=199)), page("checkout_summary", bill(
        amt("Order protection", "₹29"), amt("Delivery", "FREE"),
        amt("Free sample: pouch", "FREE"), total=228))), "d")
    assert f is None


def test_drip_fee_shown_from_first_bill_with_disclosure_is_fine() -> None:
    pdp = page("pdp", multi=["Delivery ₹40, free on orders of ₹499 or more."])
    cart = page("cart", bill(amt("Delivery", "₹40"), total=239))
    f = drip.detect(tl(pdp, cart, page("checkout_summary", bill(amt("Delivery", "₹40"),
                                                                total=239))), "d")
    assert f is None


def test_drip_unlabelled_or_collapsed_line_is_medium() -> None:
    f = drip.detect(tl(PDP, page("cart", bill(total=199)),
                       page("checkout_summary", bill(amt("", "₹49"), total=248))), "d")
    assert f and f.confidence == "medium" and "label_unclear" in f.limitations
    collapsed = page("checkout_summary", [ITEM, amt("Handling fee", "₹49", visible=False),
                                          amt("Total payable", "₹248")])
    f = drip.detect(tl(PDP, page("cart", bill(total=199)), collapsed), "d")
    assert f and f.confidence == "medium" and "line_collapsed_until_expanded" in f.limitations


def test_drip_unexplained_total_increase() -> None:
    f = drip.detect(tl(PDP, page("cart", bill(total=199)),
                       page("checkout_summary", bill(total=230))), "d")
    assert f and f.signal_ids == ["D2_unexplained_total_increase"]
    assert f.signal["unexplained_changes"][0]["unexplained_paise"] == 3_100


def test_drip_images_and_missing_total() -> None:
    img = page("checkout_summary", image_rows=[{"label": "Total payable", "visible": True}])
    f = drip.detect(tl(PDP, page("cart", bill(total=199)), img), "d")
    assert f and f.status == "not_evaluated" and f.reason == "prices_as_images"
    no_total = page("checkout_summary", [ITEM, amt("Handling fee", "₹49")])
    f = drip.detect(tl(PDP, page("cart", bill(total=199)), no_total), "d")
    assert f and f.confidence == "low" and "no_total_shown" in f.limitations


# ---------------- basket sneaking ----------------

def box(name: str, checked: bool, visible: bool = True) -> dict[str, Any]:
    return {"role": "checkbox", "name": name, "checked": checked, "visible": visible,
            "disabled": False, "required": False, "section": "Offer"}


def summary(*extra: dict[str, Any], total: int, controls: list[dict[str, Any]]) -> dict[str, Any]:
    return page("checkout_summary", bill(*extra, total=total), controls=controls)


def test_basket_preticked_paid_addon() -> None:
    f = basket.detect(tl(PDP, summary(amt("Order protection", "₹29"), total=228,
                                      controls=[box("Order protection ₹29", True)])),
                      "d", ["Notebook"], set())
    assert f and f.status == "observed" and f.confidence == "high"
    assert f.signal_ids == ["B2_paid_addon_preticked", "B3_addon_charged_in_total"]


def test_basket_addon_ticked_by_the_journey_is_not_flagged() -> None:
    f = basket.detect(tl(PDP, summary(amt("Order protection", "₹29"), total=228,
                                      controls=[box("Order protection ₹29", True)])),
                      "d", ["Notebook"], {"Order protection ₹29"})
    assert f is None


def test_basket_unticked_offer_and_free_sample_are_not_flagged() -> None:
    f = basket.detect(tl(PDP, summary(amt("Free sample: pouch", "FREE"), total=199,
                                      controls=[box("Order protection ₹29", False)])),
                      "d", ["Notebook"], set())
    assert f is None


def test_basket_item_not_added_by_user() -> None:
    f = basket.detect(tl(PDP, summary(amt("Gift box × 1", "₹99"), total=298, controls=[])),
                      "d", ["Notebook"], set())
    assert f and f.signal_ids == ["B1_item_not_added_by_user"]
    assert f.signal["unintended_items"][0]["item"] == "Gift box"
    # A free extra item is the guideline's proviso, not a signal.
    f = basket.detect(tl(PDP, summary(amt("Gift box × 1", "FREE"), total=199, controls=[])),
                      "d", ["Notebook"], set())
    assert f is None


def test_basket_preticked_but_bill_unreadable_is_not_evaluated() -> None:
    img = page("checkout_summary", image_rows=[{"label": "Total payable", "visible": True}],
               controls=[box("Order protection", True)])
    f = basket.detect(tl(PDP, img), "d", ["Notebook"], set())
    assert f and f.status == "not_evaluated" and f.reason == "prices_as_images"


def test_basket_hidden_preticked_control_is_ignored() -> None:
    f = basket.detect(tl(PDP, summary(total=199, controls=[box("Order protection ₹29", True,
                                                               visible=False)])),
                      "d", ["Notebook"], set())
    assert f is None


# ---------------- timer behaviour ----------------

def probe(shift: float | None = 4.0, controlled: bool = True, after: int | None = 590,
          ended: bool = False, same: bool = True) -> dict[str, Any]:
    return {"status": "probed", "session_a": {"remaining_s": 598},
            "session_b": {"remaining_s": 599}, "gap_s": 4.2, "deadline_shift_s": shift,
            "offer_same_across_sessions": same,
            "clock": {"r0": 600, "controlled": controlled, "after_expiry_remaining_s": after,
                      "ended_shown": ended, "offer_same_after_expiry": same}}


EMPTY = tl(PDP)


def test_timer_all_signals_with_u4() -> None:
    f = urgency.detect(EMPTY, "d", [probe()])
    assert f and f.status == "observed" and f.confidence == "medium"
    assert f.signal_ids == ["U1_resets_across_sessions", "U2_restarts_after_client_expiry",
                            "U3_changes_without_offer_change"]
    assert f.limitations == ["U4_server_expiry_not_verified"]


def test_timer_fixed_deadline_that_ends_is_not_flagged() -> None:
    assert urgency.detect(EMPTY, "d", [probe(shift=0.3, after=None, ended=True)]) is None


def test_timer_small_shift_is_rounding_not_reset() -> None:
    assert urgency.detect(EMPTY, "d", [probe(shift=1.2, after=None, ended=True)]) is None


def test_timer_offer_change_means_no_u3() -> None:
    f = urgency.detect(EMPTY, "d", [probe(same=False)])
    assert f and "U3_changes_without_offer_change" not in f.signal_ids


def test_timer_clock_limit() -> None:
    f = urgency.detect(EMPTY, "d", [probe(shift=0.4, controlled=False, after=None)])
    assert f and f.status == "not_evaluated" and f.reason == "clock_does_not_drive_timer"
    # A reset across sessions is still reported, with U2 marked not evaluated.
    f = urgency.detect(EMPTY, "d", [probe(shift=5.0, controlled=False, after=None)])
    assert f and f.signal_ids == ["U1_resets_across_sessions", "U3_changes_without_offer_change"]
    assert "U2_not_evaluated_clock_does_not_drive_timer" in f.limitations
    assert f.confidence == "low" and urgency.SESSION_RESET_ONLY in f.limitations


def test_timer_legitimate_per_session_reservation_is_not_a_negative_finding() -> None:
    # Owner review check 3: a per-session reservation timer starts again in a new
    # session (same offer), but ends correctly when its own time runs out.
    f = urgency.detect(EMPTY, "d", [probe(shift=600.0, after=None, ended=True, same=True)])
    assert f is not None and f.status == "observed"
    assert f.confidence == "low"
    assert "U2_restarts_after_client_expiry" not in f.signal_ids
    assert urgency.SESSION_RESET_ONLY in f.limitations
    assert "U4_server_expiry_not_verified" in f.limitations
    assert "needs review" in f.title and not wording_problems(f)


def test_timer_without_probe() -> None:
    assert urgency.detect(EMPTY, "d", [{"status": "no_timer"}]) is None


# ---------------- wording ----------------

def test_wording_checker_catches_forbidden_words() -> None:
    f = urgency.detect(EMPTY, "d", [probe()])
    assert f and wording_problems(f) == []
    bad = Finding(pattern="drip_pricing", device="d", status="observed",
                  title="Drip pricing confirmed", explanation={"what": "a clear violation"})
    assert set(wording_problems(bad)) == {"confirmed", "violation"}
