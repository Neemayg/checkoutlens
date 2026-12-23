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
    p = probe()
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
