"""Named regression tests for the three false-positive checks the owner asked to keep.

1. A fee that was clearly disclosed on an earlier page must not trigger drip pricing.
2. An add-on the shopper chose must not trigger basket sneaking.
3. A timer that restarts only because of a legitimate per-session reservation must not
   become a strong finding (it stays low confidence and says why).
They use the same synthetic page extracts as test_p5_units.py (no browser).
"""

from typing import Any

from test_p5_units import PDP, amt, bill, box, page, probe, summary, tl

from checkoutlens_detect import basket, drip, urgency
from checkoutlens_detect.findings import wording_problems

FEE_NOTE = "A handling fee of ₹49 applies, added at checkout."


def late_fee_summary() -> dict[str, Any]:
    return page("checkout_summary", bill(amt("Handling fee", "₹49"), total=248))


def test_fee_disclosed_on_the_product_page_is_not_drip_pricing() -> None:
    pdp = page("pdp", [amt("", "₹199", section="Notebook")], multi=[FEE_NOTE])
    assert drip.detect(tl(pdp, page("cart", bill(total=199)), late_fee_summary()), "d") is None


def test_fee_disclosed_on_the_cart_page_is_not_drip_pricing() -> None:
    cart = page("cart", bill(total=199), multi=[FEE_NOTE])
    assert drip.detect(tl(PDP, cart, late_fee_summary()), "d") is None


def test_the_same_fee_with_no_earlier_disclosure_is_still_found() -> None:
    # Guards the suppression above: it must not make the detector blind.
    f = drip.detect(tl(PDP, page("cart", bill(total=199)), late_fee_summary()), "d")
    assert f is not None and f.status == "observed"


def test_addon_the_shopper_selected_is_not_basket_sneaking() -> None:
    chosen = {"Order protection ₹29"}
    s = summary(amt("Order protection", "₹29"), total=228,
                controls=[box("Order protection ₹29", True)])
    assert basket.detect(tl(PDP, s), "d", ["Notebook"], chosen) is None


def test_selecting_one_addon_does_not_excuse_a_different_preticked_one() -> None:
    chosen = {"Gift wrap ₹20"}
    s = summary(amt("Gift wrap", "₹20"), amt("Order protection", "₹29"), total=248,
                controls=[box("Gift wrap ₹20", True), box("Order protection ₹29", True)])
    f = basket.detect(tl(PDP, s), "d", ["Notebook"], chosen)
    assert f is not None and f.status == "observed"


def test_per_session_timer_reset_is_not_a_strong_finding() -> None:
    # Same offer, restarts only in a new session, ends correctly in its own time.
    f = urgency.detect(tl(PDP), "d", [probe(shift=600.0, after=None, ended=True, same=True)])
    assert f is not None
    assert f.confidence == "low"
    assert "U2_restarts_after_client_expiry" not in f.signal_ids
    assert urgency.SESSION_RESET_ONLY in f.limitations
    assert "U4_server_expiry_not_verified" in f.limitations
    assert "needs review" in f.title and not wording_problems(f)


def test_server_driven_timer_is_not_evaluated_not_a_finding() -> None:
    f = urgency.detect(tl(PDP), "d", [probe(shift=0.4, controlled=False, after=None)])
    assert f is not None and f.status == "not_evaluated"
    assert f.reason == "clock_does_not_drive_timer"
