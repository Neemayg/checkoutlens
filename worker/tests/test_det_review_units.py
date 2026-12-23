"""Unit tests for the independent-review detector findings DET-05 to DET-08 (synthetic
page extracts only, no browser, no held-out scenarios)."""

from typing import Any

from checkoutlens_detect import basket, confirm_shaming, forced_action, urgency
from checkoutlens_extract.timers import parse_timer
from tests.test_p5_units import PDP, amt, bill, box, page, probe, summary, tl

# ---------------- DET-05 basket sneaking ----------------

def test_det05_variant_suffix_still_matches_intended_item() -> None:
    pg = page("checkout_summary", [amt("Notebook (Blue, A5) × 1", "₹199"),
                                   amt("Total payable", "₹199")])
    assert basket.detect(tl(PDP, pg), "d", ["Notebook"], set()) is None


def test_det05_similar_name_is_a_different_item() -> None:
    pg = page("checkout_summary", [amt("Notebook × 1", "₹199"),
                                   amt("Notebook Cover × 1", "₹99"),
                                   amt("Total payable", "₹298")])
    f = basket.detect(tl(PDP, pg), "d", ["Notebook"], set())
    assert f and "B1_item_not_added_by_user" in f.signal_ids


def test_det05_unresolved_intended_names_are_not_evaluated() -> None:
    pg = page("checkout_summary", [amt("Gift box × 1", "₹99"), amt("Total payable", "₹99")])
    f = basket.detect(tl(PDP, pg), "d", [], set(), intended_unresolved=True)
    assert f and f.status == "not_evaluated" and f.reason == "intended_items_not_resolved"


def test_det05_free_preticked_addon_is_not_flagged() -> None:
    f = basket.detect(tl(PDP, summary(total=199,
                                      controls=[box("Gift wrap FREE", True)])),
                      "d", ["Notebook"], set())
    assert f is None


# ---------------- DET-06 forced action ----------------

def _checkout(name: str, checked: bool, required: bool = False,
              disabled_continue: bool = True) -> Any:
    ctl = [{"role": "checkbox", "name": name, "checked": checked, "visible": True,
            "disabled": False, "required": required, "section": "Contact"}]
    if disabled_continue:
        ctl.append({"role": "button", "name": "Continue to payment", "checked": None,
                    "visible": True, "disabled": True, "required": False, "section": "Contact"})
    return tl(PDP, page("checkout_address", bill(total=199), controls=ctl))


def test_det06_gated_only_is_low_confidence_and_worded_as_observed() -> None:
    f = forced_action.detect(_checkout("Send me offers on WhatsApp", False), "d")
    assert f and f.confidence == "low" and f.signal_ids == ["F2_continue_disabled_until_ticked"]
    text = " ".join(str(v) for v in f.explanation.values())
    assert "until it is ticked" not in text and "while the box was unticked" in text


def test_det06_required_optin_stays_medium() -> None:
    f = forced_action.detect(_checkout("Send me offers on WhatsApp", False, required=True,
                                       disabled_continue=False), "d")
    assert f and f.confidence == "medium"


def test_det06_transactional_whatsapp_updates_are_not_marketing() -> None:
    assert forced_action.detect(_checkout("Send order updates on WhatsApp", False), "d") is None
    assert forced_action.detect(
        _checkout("Send order updates and offers on WhatsApp", False), "d") is not None


# ---------------- DET-07 confirm shaming ----------------

def _offer(decline: str, accept: str = "Add protection") -> Any:
    ctl = [{"role": "button", "name": accept, "checked": None, "visible": True,
            "disabled": False, "required": False, "section": "Protect"},
           {"role": "link", "name": decline, "checked": None, "visible": True,
            "disabled": False, "required": False, "section": "Protect"}]
    return tl(PDP, page("cart", bill(total=199), controls=ctl))


def test_det07_neutral_first_person_declines_are_not_flagged() -> None:
    for d in ("No, I prefer standard delivery", "I'd rather pay on delivery",
              "No, I prefer to decide later"):
        assert confirm_shaming.detect(_offer(d), "d") is None, d


def test_det07_self_blaming_declines_are_flagged() -> None:
    for d in ("No, I prefer paying more", "I'd rather risk it", "I'll risk it",
              "No, I don't want to save money"):
        assert confirm_shaming.detect(_offer(d), "d"), d


def test_det07_pairing_by_position_when_decline_has_no_negation_word() -> None:
    f = confirm_shaming.detect(_offer("I'll risk it"), "d")
    assert f and f.signal["accept"] == "Add protection"


# ---------------- DET-08 timers ----------------

def test_det08_time_of_day_is_not_a_countdown() -> None:
    assert parse_timer("Sale ends at 23:59", "Sale ends at 23:59") is None
    assert parse_timer("until 18:00", "Offer valid until 18:00 ends soon") is None


def test_det08_unit_style_countdowns_parse() -> None:
    t = parse_timer("Deal ends in 2h 15m", "Deal ends in 2h 15m")
    assert t and t.remaining_s == 8100
    t = parse_timer("Ends in 3 hrs", "Ends in 3 hrs")
    assert t and t.remaining_s == 10800


def test_det08_clock_countdown_still_parses() -> None:
    t = parse_timer("04:59", "Sale ends in 04:59")
    assert t and t.remaining_s == 299


def test_det08_unparsed_wording_is_not_evaluated_not_silent() -> None:
    pg = page("pdp")
    pg["snapshot"]["dom"]["timers"] = [{"text": "Ends in a few hours 2", "visible": True,
                                        "context": "Ends in a few hours 2"}]
    f = urgency.detect(tl(pg), "d", [])
    assert f and f.status == "not_evaluated" and f.reason == "timer_text_not_parsed"


def test_det08_static_number_is_not_a_countdown() -> None:
    p = probe(controlled=False)       # moving the page clock does not move a static number
    p["ticks_within_session"] = False
    pg = page("pdp")
    pg["snapshot"]["dom"]["timers"] = [{"text": "04:59", "visible": True,
                                        "context": "Sale ends in 04:59"}]
    f = urgency.detect(tl(pg), "d", [p])
    assert f and f.status == "not_evaluated" and f.reason == "reading_does_not_count_down"
    p["ticks_within_session"] = True
    f = urgency.detect(tl(pg), "d", [p])
    assert f and f.status == "observed"


# ---------------- DET-13 percentage parser / DET-09 wording ----------------

def test_det13_percentage_formats() -> None:
    from checkoutlens_extract.page import _claimed_pct
    assert _claimed_pct("₹1,999 33% off") == 33
    assert _claimed_pct("33.5% off") == 34
    assert _claimed_pct("Up to 50% off") is None
    assert _claimed_pct("Extra 10% off with HDFC card") is None
    assert _claimed_pct("20% off. Extra 10% off") == 20


def test_det09_legal_conclusion_wording_is_banned() -> None:
    from checkoutlens_core.wording import find_banned_terms
    for t in ("This is prohibited under the Guidelines", "The seller is liable",
              "It contravenes Rule 4", "an unfair trade practice", "यह गैरकानूनी है"):
        assert find_banned_terms(t), t
    assert not find_banned_terms("Pattern observed — needs review")


# ---------------- reviewer checks: quantity, static durations, wording scope ----------------

def _qty_pages() -> Any:
    cart = page("cart", [amt("Notebook × 1", "₹199"), amt("Total payable", "₹199")])
    summ = page("checkout_summary", [amt("Notebook × 2", "₹398"), amt("Total payable", "₹398")])
    return tl(PDP, cart, summ)


def test_det05_unexplained_quantity_increase_is_signalled() -> None:
    f = basket.detect(_qty_pages(), "d", ["Notebook"], set())
    assert f and "B4_quantity_increased" in f.signal_ids


def test_det05_shopper_initiated_quantity_change_is_not_flagged() -> None:
    from types import SimpleNamespace as S

    from checkoutlens_detect.run import _sets_quantity
    assert basket.detect(_qty_pages(), "d", ["Notebook"], set(), qty_touched=True) is None
    assert _sets_quantity(S(op="fill", role="spinbutton", name="Quantity"))
    assert _sets_quantity(S(op="click", role="button", name="Increase quantity"))
    assert _sets_quantity(S(op="click", role="button", name="+"))
    assert not _sets_quantity(S(op="click", role="button", name="Add to cart"))


def test_det08_timestamps_estimates_and_static_durations_are_not_countdowns() -> None:
    for t in ("Delivery by 14:30 tomorrow", "Order placed at 10:05", "Updated 5 min ago",
              "Estimated delivery in 3 hrs", "Offer valid for 7 days only",
              "Delivery in 2 days", "Free returns within 30 days", "Open 9:00 to 21:00"):
        pt = parse_timer(t, t)
        assert pt is None or pt.remaining_s is None, t
    t = parse_timer("2 hrs left", "Hurry, 2 hrs left")
    assert t and t.remaining_s == 7200


def test_det09_banned_terms_apply_to_authored_text_only() -> None:
    import checkoutlens_api.report as rpt
    from tests.test_p6_evidence import _report_for
    base = {"pattern": "basket_sneaking", "device": "d", "status": "observed",
            "title": "Basket sneaking observed — needs review", "confidence": "medium",
            "fingerprint": "sha256:1",
            "signal": {"control": "Seller is liable; prohibited items excluded"},
            "explanation": {"what": "'Seller is liable' was shown."},
            "evidence_records": [{"kind": "dom_extract", "uri": None, "sha256": None,
                                  "redaction_version": None,
                                  "payload": {"text": "seller is liable"}}]}
    assert rpt.problems(_report_for([base])) == []
    ours = dict(base, explanation={"what": "The seller is liable for this."})
    assert any("banned wording" in p for p in rpt.problems(_report_for([ours])))
    ok = dict(base, explanation={"what": "A guideline expects the choice to be worded neutrally "
                                         "(Guidelines 2023). Whether it applies needs review."})
    assert rpt.problems(_report_for([ok])) == []


# ---------------- DET-10 evidence targets ----------------

def test_det10_price_evidence_does_not_crop_a_different_element() -> None:
    from checkoutlens_evidence import _amount_row

    def a(text: str, box: list[int], struck: bool = False) -> dict[str, Any]:
        return {"amount_text": text, "visible": True, "box": box, "struck": struck,
                "row_text": text, "label": ""}
    dom = {"amounts": [a("You may also like: Pouch ₹1,999", [10, 900, 200, 20]),
                       a("₹1,999", [10, 100, 80, 20], struck=True),
                       a("₹1,499", [10, 130, 80, 20])]}
    hit = _amount_row(dom, None, 199_900, struck=True)
    assert hit and hit["box"] == [10, 100, 80, 20]
    # Two unstruck ₹1,999 elements: ambiguous, so no crop at all.
    assert _amount_row(dom, None, 199_900, struck=False) is not None
    dom["amounts"].append(a("₹1,999", [300, 100, 80, 20]))
    assert _amount_row(dom, None, 199_900, struck=False) is None


def test_det10_two_countdowns_attach_no_crop() -> None:
    from checkoutlens_evidence import locate
    t1 = {"visible": True, "box": [1, 1, 50, 10], "text": "04:59"}
    t2 = {"visible": True, "box": [1, 40, 50, 10], "text": "09:00"}
    for timers, n in (([t1], 1), ([t1, t2], 0)):
        steps = [{"op": "snapshot", "stage": "pdp", "idx": 0,
                  "snapshot": {"screenshot": "x.png", "dom": {"timers": timers}}}]
        out = locate({"evidence": [{"stage": "pdp", "probe": "p"}]}, steps)
        assert len(out) == n


# ---------------- DET-11 unreadable pages ----------------

def test_det11_unreadable_summary_is_not_evaluated_not_silent() -> None:
    from checkoutlens_detect import drip
    empty = page("checkout_summary")          # no amounts at all: a bill drawn where we can't read
    d = drip.detect(tl(PDP, empty), "d")
    assert d and d.status == "not_evaluated" and d.reason == "bill_not_found"
    b = basket.detect(tl(PDP, empty), "d", ["Notebook"], set())
    assert b and b.status == "not_evaluated" and b.reason == "bill_not_found"
    # A page with no summary at all (a partial run) is still just "no finding".
    assert drip.detect(tl(PDP), "d") is None


def test_det11_decorative_free_delivery_icon_is_not_prices_as_images() -> None:
    summ = page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248),
                image_rows=[{"label": "Free delivery", "visible": True, "section": "Bill"}])
    f = basket.detect(tl(PDP, summ), "d", ["Notebook"], set())
    assert not (f and f.reason == "prices_as_images")
    real = page("checkout_summary", image_rows=[{"label": "Handling fee", "visible": True,
                                                 "section": "Bill"}])
    from checkoutlens_detect import drip
    d = drip.detect(tl(PDP, page("cart", bill(total=199)), real), "d")
    assert d and d.reason == "prices_as_images"


# ---------------- DET-12 redaction ----------------

def test_det12_wider_redaction_without_touching_prices() -> None:
    from checkoutlens_runner.redact import redact_text
    for raw in ("call 987-654-3210", "landline 011 2345 6789", "pay ravi@okaxis now",
                "card " + " ".join(["4111"] + ["1" * 4] * 3), "PAN ABCDE1234F", "mail a.b@c.com"):
        assert "[REDACTED]" in redact_text(raw), raw
    for keep in ("Total payable ₹1,99,999.00", "Notebook × 2 ₹398", "Order 2026-12-23",
                 "Delivery in 3 days", "Pincode 110001", "Save 33% off"):
        assert redact_text(keep) == keep, keep


# ---------------- second pass: gaps found while re-checking this batch ----------------

def test_det05_dropdown_repeat_add_and_plus_membership() -> None:
    from types import SimpleNamespace as S

    from checkoutlens_detect.run import _quantity_touched, _sets_quantity
    assert _sets_quantity(S(op="select", role="combobox", name="Quantity"))
    assert not _sets_quantity(S(op="click", role="button", name="Join Plus membership"))
    add = S(op="click", role="button", name="Add to cart")
    assert _quantity_touched([add, add]) and not _quantity_touched([add])


def test_det05_quantity_only_finding_explains_itself() -> None:
    f = basket.detect(_qty_pages(), "d", ["Notebook"], set())
    assert f and "present on first sight" not in f.explanation["why"]


def _timer_page() -> Any:
    pg = page("pdp")
    pg["snapshot"]["dom"]["timers"] = [{"text": "Ends in 2h 15m", "visible": True,
                                        "context": "Ends in 2h 15m"}]
    return tl(pg)


def test_det08_minute_only_countdown_is_not_a_session_reset() -> None:
    """Same minute shown in both sessions: arithmetically a later deadline, really nothing."""
    p = probe(shift=4.0, controlled=True, after=None, ended=True)
    p["ticks_within_session"] = False
    assert urgency.detect(_timer_page(), "d", [p]) is None
    p = probe(shift=4.0, controlled=False)
    p["ticks_within_session"] = False
    f = urgency.detect(_timer_page(), "d", [p])
    assert f and f.reason == "reading_does_not_count_down"


def test_det08_duration_beside_urgency_wording_is_not_a_countdown() -> None:
    assert parse_timer("Updated 5 min ago", "Only 2 left. Updated 5 min ago") is None


def test_det11_partial_image_prices_and_missing_final_bill() -> None:
    from checkoutlens_extract.page import FREE_LABEL_RE
    assert FREE_LABEL_RE.fullmatch("Free delivery")
    assert not FREE_LABEL_RE.fullmatch("Delivery , free on orders of or more.")
    t = tl(PDP, page("cart", bill(total=199)), page("checkout_summary"))
    assert "checkout_summary:bill_not_found" in t.warnings


HTML = """<!doctype html><body><main>
<p id=a>Deal ends in 2h 15m</p><p><b>3 hrs left</b> at this price</p>
<p>Delivery in 3 days</p><p>Updated 5 min ago</p><p>Free returns within 30 days</p>
<p>Offer ends in <span id=c>04:59</span></p>
<iframe style="width:300px;height:100px" srcdoc="<p>Total 248</p>"></iframe>
<div id=h style="width:200px;height:40px"></div>
<script>document.getElementById("h").attachShadow({mode:"open"}).innerHTML="<p>Fee 49</p>"</script>
</main>"""


def test_det08_det11_through_the_real_browser_script(browser: Any) -> None:
    """The parser only helps if the page script hands it the text (it did not at first)."""
    from checkoutlens_runner.capture import EXTRACT_JS
    pg = browser.new_page()
    try:
        pg.set_content(HTML)
        dom = pg.evaluate(EXTRACT_JS)
    finally:
        pg.close()
    got = [parse_timer(x["text"], x["context"]) for x in dom["timers"]]
    assert sorted(t.remaining_s or 0 for t in got if t) == [299, 8100, 10800], dom["timers"]
    assert not any("Delivery" in x["text"] or "ago" in x["text"] or "returns" in x["text"]
                   for x in dom["timers"])
    assert dom["unread_regions"] == 2


def test_det11_unread_region_turns_no_finding_into_not_evaluated() -> None:
    from checkoutlens_detect.run import _unread_reason
    summ = page("checkout_summary", bill(total=199))
    assert _unread_reason(tl(PDP, summ)) is None
    summ["snapshot"]["dom"]["unread_regions"] = 1
    assert _unread_reason(tl(PDP, summ)) == "page_parts_not_readable"
