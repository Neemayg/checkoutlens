"""Reading and checking pasted bills. The layouts imitate how Indian shops lay out a bill; they
were written for these tests, not captured from a shop, so they don't measure accuracy on real ones.
"""

import pytest

pytest.importorskip("fastapi")
from checkoutlens_api import bills  # noqa: E402
from checkoutlens_api.report import wording_problems  # noqa: E402

LAYOUTS = {
    "one_line": ("Notebook set ₹199\nDelivery ₹40\nHandling fee ₹49\nTotal ₹288", 28800, 3),
    "price_below": ("Order Summary\nItems:\n₹1,299.00\nDelivery:\n₹40.00\nTotal:\n₹1,339.00\n"
                    "Promotion Applied:\n-₹40.00\nOrder Total:\n₹1,299.00\n"
                    "Your Savings: ₹700.00 (35%)", 129900, 3),
    "mrp_and_discount": ("Price (1 item)\n₹999\nDiscount\n− ₹500\nPlatform Fee\n₹7\n"
                         "Delivery Charges\n₹40 Free\nTotal Amount\n₹506\n"
                         "You will save ₹493 on this order", 50600, 4),
    "struck_prices": ("Bill details\nItems total\nSaved ₹30\n₹230 ₹200\nDelivery charge\n₹25 FREE\n"
                      "Handling charge\n₹11\nTip for your delivery partner ₹20\nGrand total\n₹231\n"
                      "You might also like\nChips ₹20", 23100, 4),
    "restaurant": ("Paneer x 1 ₹280\nNaan x 2 ₹90\nItem Total ₹370\nGST ₹18.50\n"
                   "Delivery Fee | 3 kms ₹35\nPlatform fee ₹10\nTo Pay ₹434", 43400, 6),
    "no_symbol": ("Bread 45.00\nMilk 60\nPacking charge 5\nTotal 110.00", 11000, 3),
    "columns": ("Subtotal\nShipping\nTotal\n₹500\n₹50\n₹550", 55000, 2),
}


def _check(text: str, first: int | None = None) -> dict[str, object]:
    got = bills.read(text)
    lines = [bills.Line(x["label"], x["kind"], x["paise"]) for x in got["lines"]]
    out = bills.check(lines, got["total_paise"], first)
    assert not wording_problems(bills.authored(out))
    return out


@pytest.mark.parametrize("name", LAYOUTS)
def test_common_layouts_are_read_and_add_up(name: str) -> None:
    text, total, n = LAYOUTS[name]
    got = bills.read(text)
    assert got["total_paise"] == total and len(got["lines"]) == n, got
    assert _check(text)["adds_up"], got


@pytest.mark.parametrize("name", ["Rain surcharge", "Surcharge", "Late night surcharge"])
def test_a_surcharge_is_a_charge_not_a_thing_you_bought(name: str) -> None:
    assert bills.read(f"Vegetables ₹643\n{name} ₹25\nTotal ₹668")["lines"][1]["kind"] == "fee"


def _marked(out: dict[str, object]) -> list[str]:
    return [x["label"] for x in out["lines"] if x["marked"]]  # type: ignore[attr-defined]


def test_only_what_came_after_the_first_price_is_marked() -> None:
    text = LAYOUTS["one_line"][0]
    assert _marked(_check(text, 23900)) == ["Handling fee"]
    assert _marked(_check(text, 19900)) == ["Delivery", "Handling fee"]
    same = _check(text, 28800)
    assert same["headline"] == "Nothing was added" and _marked(same) == []
    assert "less than you first saw" in str(_check(text, 30000)["headline"])


def test_unexplained_and_ambiguous_differences_are_said_plainly() -> None:
    out = _check(LAYOUTS["one_line"][0], 20800)              # ₹80 more; no charges make ₹80
    assert _marked(out) == [] and "No single charge" in out["notes"][0]  # type: ignore[index]
    two = _check("Pen ₹100\nHandling fee ₹20\nPlatform fee ₹20\nTotal ₹140", 12000)
    assert not two["sure"] and "likeliest" in two["notes"][0]  # type: ignore[index]


def test_wrong_sums_are_reported() -> None:
    out = _check("Pen ₹100\nDelivery ₹40\nTotal ₹190", None)
    assert not out["adds_up"] and "₹50 more" in out["notes"][0]  # type: ignore[index]


def test_tax_already_inside_the_price_is_not_an_extra() -> None:
    out = _check("Lamp ₹1,180\nGST ₹180\nTotal ₹1,180", 118000)
    assert out["adds_up"] and out["tax_inside"] and out["headline"] == "Nothing was added"


def test_text_without_a_bill_and_links() -> None:
    assert bills.read("Hello, how are you?\n\n") == {"lines": [], "total_paise": None}
    assert bills.link_host("https://www.shop.example/cart/view?id=1") == "shop.example"
    assert bills.link_host("Delivery ₹40.in total") is None


@pytest.mark.parametrize("paise,text", [(0, "₹0"), (4950, "₹49.50"), (10480000, "₹1,04,800"),
                                        (-5000, "−₹50"), (99900, "₹999")])
def test_rupees(paise: int, text: str) -> None:
    assert bills.rupees(paise) == text


def test_a_huge_or_odd_paste_is_quick() -> None:
    import time
    t = time.monotonic()
    for text in ("a" * 20_000, "₹1 " * 6_000, "fee ₹1\n" * 3_000, "1 " * 10_000, "((₹1/" * 4_000):
        got = bills.read(text)
        if got["lines"]:
            bills.check([bills.Line(x["label"], x["kind"], x["paise"]) for x in got["lines"]],
                        100_000, 5_000)
    assert time.monotonic() - t < 3
