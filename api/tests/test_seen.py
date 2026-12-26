"""Pages read with the Chrome button: which lines, which first price, and what one look at a page
can and cannot show. The pages are written for these tests; none comes from a shop."""

import time
from typing import Any

import pytest

pytest.importorskip("fastapi")
from pydantic import ValidationError  # noqa: E402

from checkoutlens_api import bills, seen  # noqa: E402
from checkoutlens_api.report import wording_problems  # noqa: E402


def amount(text: str, label: str = "", section: str = "Bill", **kw: Any) -> dict[str, Any]:
    return {"amount_text": text, "label": label, "row_text": f"{label} {text}".strip(),
            "section": section, "struck": False, "has_control": False, **kw}


def page(heading: str, *amounts: dict[str, Any], **kw: Any) -> seen.Page:
    return seen.Page(heading=heading, amounts=list(amounts), **kw)


def box(name: str, checked: bool = True) -> dict[str, Any]:
    return {"role": "checkbox", "name": name, "section": "Extras", "checked": checked,
            "disabled": False, "required": False}


def button(name: str, **kw: Any) -> dict[str, Any]:
    return {"role": "button", "name": name, "section": "Extras", "checked": None,
            "disabled": False, "required": False, **kw}


BELL = page("Brass Bell", amount("₹499", section="Brass Bell"))
CART = page("Your cart", amount("₹499", "Brass Bell × 1"), amount("₹40", "Delivery"),
            amount("₹539", "Total"))
FINAL = page("Order summary", amount("₹499", "Brass Bell × 1"), amount("₹40", "Delivery"),
             amount("₹49", "Handling fee"), amount("₹588", "Total payable"))


def _result(*pages: seen.Page) -> dict[str, Any]:
    got = seen.read(list(pages))
    lines = [bills.Line(x["label"], x["kind"], x["paise"]) for x in got["lines"]]
    out = bills.check(lines, got["total_paise"], got["first_paise"])
    assert not wording_problems(bills.authored(out) + seen.authored(got))
    return {**got, **out}


def _marked(out: dict[str, Any]) -> list[str]:
    return [x["label"] for x in out["lines"] if x["marked"]]


def test_a_fee_that_came_after_the_product_page_is_found() -> None:
    out = _result(BELL, CART, FINAL)
    assert out["first_paise"] == 49900 and out["total_paise"] == 58800 and out["adds_up"]
    assert _marked(out) == ["Delivery", "Handling fee"]


def test_a_charge_the_product_page_told_you_about_was_not_added_later() -> None:
    told = page("Brass Bell", amount("₹499", section="Brass Bell"),
                texts=["Delivery ₹40 is added at checkout (free on orders of ₹500 or more)."])
    assert _marked(_result(told, FINAL)) == ["Handling fee"]


def test_the_quantity_counts_towards_the_first_price() -> None:
    two = page("Order summary", amount("₹998", "Brass Bell × 2"), amount("₹998", "Total"))
    assert seen.read([BELL, two])["first_paise"] == 99800


def test_without_a_product_page_the_cart_is_the_first_price_when_it_held_the_same_things() -> None:
    assert _marked(_result(CART, FINAL)) == ["Handling fee"]
    other = page("Your cart", amount("₹99", "Pens × 1"), amount("₹99", "Total"))
    assert seen.read([other, FINAL])["first_paise"] is None


def test_a_bill_alone_leaves_the_first_price_to_the_person() -> None:
    got = seen.read([FINAL])
    assert got["first_paise"] is None and len(got["lines"]) == 3


def test_the_last_bill_counts_and_a_product_page_alone_is_not_a_bill() -> None:
    assert seen.read([FINAL, BELL])["total_paise"] == 58800
    got = seen.read([BELL])
    assert got["lines"] == [] and got["total_paise"] is None
    assert any("final bill" in n for n in got["notes"])


def test_stopping_at_the_cart_is_said() -> None:
    assert any("cart" in n for n in seen.read([BELL, CART])["notes"])
    assert not any("cart" in n for n in seen.read([BELL, CART, FINAL])["notes"])


def test_a_ticked_paid_extra_is_reported_without_saying_who_ticked_it() -> None:
    ticked = FINAL.model_copy(update={"controls": [seen.Control(**box("Order protection ₹29"))]})
    [n] = _result(CART, ticked)["noticed"]
    assert n["pattern"] == "basket_sneaking" and "Order protection ₹29" in n["what"]
    assert "If you didn't tick" in n["advice"] and "already" not in n["what"]


@pytest.mark.parametrize("controls", [
    [box("Order protection ₹29", checked=False)], [box("Free gift wrap")],
    [box("Save this address")]])
def test_unticked_free_and_ordinary_boxes_are_not_reported(controls: list[dict[str, Any]]) -> None:
    p = FINAL.model_copy(update={"controls": [seen.Control(**c) for c in controls]})
    assert seen.read([p])["noticed"] == []


def test_a_box_unticked_on_a_later_page_is_not_reported() -> None:
    on = CART.model_copy(update={"controls": [seen.Control(**box("Order protection ₹29"))]})
    off = FINAL.model_copy(update={"controls": [seen.Control(**box("Order protection ₹29",
                                                                   False))]})
    assert seen.read([on, off])["noticed"] == []


def test_shaming_wording_and_a_required_sign_up_are_reported() -> None:
    p = FINAL.model_copy(update={"controls": [
        seen.Control(**button("Add protection")),
        seen.Control(**button("No, I don't care if my order arrives broken")),
        seen.Control(**{**box("Send me offers on WhatsApp", False), "required": True}),
        seen.Control(**button("Continue", disabled=True))]})
    got = seen.read([p])
    assert {n["pattern"] for n in got["noticed"]} == {"confirm_shaming", "forced_action"}


def test_a_countdown_is_noted_but_never_judged() -> None:
    p = BELL.model_copy(update={"timers": [seen.Clock(text="09:58",
                                                      context="Hurry! Deal ends in 09:58")]})
    got = seen.read([p, FINAL])
    assert got["noticed"] == [] and any("countdown" in n and "can't" in n for n in got["notes"])


def test_a_bill_the_strict_reader_cannot_read_falls_back_to_the_paste_reader() -> None:
    odd = page("Bag", amount("₹643", "Vegetables", has_control=True),
               amount("₹25", "Rain surcharge"), amount("₹668", "To pay"))
    out = _result(odd)
    assert out["adds_up"] and [x["kind"] for x in out["lines"]] == ["item", "fee"]


def test_personal_details_and_quotes_do_not_get_through() -> None:
    p = FINAL.model_copy(update={"controls": [seen.Control(**box(
        "Insurance ₹29 for asha@example.com ” illegal “"))]})
    [n] = seen.read([p])["noticed"]
    assert "asha@example.com" not in n["what"] and n["what"].count("“") == 1
    assert not wording_problems([n["what"]])


def test_pages_carry_only_what_the_rules_allow() -> None:
    for extra in ({"url": "https://shop.example/cart?user=1"}, {"html": "<p>"}, {"title": "x"}):
        with pytest.raises(ValidationError):
            seen.Page(heading="x", **extra)
    with pytest.raises(ValidationError):
        seen.Page(heading="x", controls=[{**box("a"), "href": "/x"}])
    with pytest.raises(ValidationError):
        seen.Page(heading="x", texts=["a" * 5000])


def test_rows_of_endless_digits_do_not_keep_the_computer_busy() -> None:
    junk = amount("1," * 100, "9" * 190)
    pages = [page(f"Bill {i}", *[junk] * 399, amount("₹5", "Total")) for i in range(8)]
    start = time.process_time()
    assert seen.read(pages)["total_paise"] == 500
    assert time.process_time() - start < 1
