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


# Review finding DET-02: ordinary checkouts that must not get a confident drip finding.
def test_review_det02_drip_false_positives() -> None:
    from test_p5_units import ITEM, PDP, amt, page, tl

    from checkoutlens_detect import drip
    from checkoutlens_extract.money import find_amounts

    def bill(*extra: dict[str, Any], total: str, item: dict[str, Any] = ITEM) -> list[Any]:
        return [item, *extra, amt("Total payable", total)]

    # GST breakdown for a tax-inclusive price, total unchanged: not a late charge.
    assert drip.detect(tl(PDP, page("cart", bill(total="₹199")), page(
        "checkout_summary", bill(amt("GST (included)", "₹30.36"), total="₹199"))), "d") is None
    # Total rounded up by 40 paise: below the D2 tolerance.
    nb = amt("Notebook × 1", "₹199.60")
    assert drip.detect(tl(PDP, page("cart", bill(total="₹199.60", item=nb)), page(
        "checkout_summary", bill(amt("Round off", "₹0.40"), total="₹200", item=nb))), "d") is None
    # Delivery fee first shown on the cart page (the first bill): reported, but low confidence.
    f = drip.detect(tl(PDP, page("cart", bill(amt("Delivery", "₹40"), total="₹239")),
                       page("checkout_summary", bill(amt("Delivery", "₹40"), total="₹239"))), "d")
    assert f is not None and f.confidence == "low"
    assert "first_shown_on_first_bill_page" in f.limitations
    # A spaced dash between label and amount is a separator, not a minus sign.
    assert [a.paise for _, a in find_amounts("Delivery - ₹40") if a] == [4000]
    assert [a.paise for _, a in find_amounts("−₹50") if a] == [-5000]
    # The same fee appearing only at the summary, after a cart without it, stays high.
    f = drip.detect(tl(PDP, page("cart", bill(total="₹199")),
                       page("checkout_summary", bill(amt("Platform fee", "₹40"), total="₹239"))),
                    "d")
    assert f is not None and f.status == "observed" and f.confidence == "high"
