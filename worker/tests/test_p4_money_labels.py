"""Phase 4 unit tests: Indian price parser and the label dictionary."""

import pytest

from checkoutlens_extract.labels import classify, item_name_qty
from checkoutlens_extract.money import find_amounts, parse_amount, strip_amounts


@pytest.mark.parametrize(("text", "paise"), [
    ("₹1,04,800", 10_480_000), ("₹1,048.50", 104_850), ("₹0", 0), ("₹ 199", 19_900),
    ("Rs. 1048.00", 104_800), ("Rs 1,048", 104_800), ("INR 1,048", 104_800),
    ("INR 1,04,800.75", 10_480_075), ("1,048/-", 104_800), ("1048 /-", 104_800),
    ("₹104,800", 10_480_000), ("−₹50", -5_000), ("- ₹50", -5_000), ("₹1,23,45,678", 1_234_567_800),
    ("FREE", 0), ("Free", 0), ("मुफ़्त", 0),
])
def test_parse_amount(text: str, paise: int) -> None:
    r = parse_amount(text)
    assert r.amount is not None, r.warnings
    assert r.amount.paise == paise


@pytest.mark.parametrize(("text", "warning"), [
    ("₹199 – ₹299", "price_range"), ("₹100 to ₹200", "price_range"),
    ("₹1,0,48", "malformed_amount"), ("₹199 and ₹40", "several_amounts"),
    ("Delivery", "no_amount"), ("", "no_amount"), ("free-form text", "no_amount"),
])
def test_ambiguous_amounts_are_not_guessed(text: str, warning: str) -> None:
    r = parse_amount(text)
    assert r.amount is None and warning in r.warnings


def test_find_and_strip() -> None:
    text = "Delivery ₹40, free on orders of ₹499 or more."
    assert [a.paise for _, a in find_amounts(text) if a] == [4_000, 49_900]
    assert strip_amounts("Delivery: ₹40") == "Delivery"
    assert strip_amounts("Notebook pack (5) × 1 ₹199") == "Notebook pack (5) × 1"


@pytest.mark.parametrize(("label", "kind", "canonical"), [
    ("Delivery", "delivery", "delivery"), ("Delivery charge", "delivery", "delivery"),
    ("Shipping", "delivery", "delivery"), ("Handling fee", "fee", "handling_fee"),
    ("Packaging charge", "fee", "packaging_fee"), ("Convenience fee", "fee", "convenience_fee"),
    ("Other charges", "fee", "other_charges"), ("GST (18%)", "tax", "gst"),
    ("Total payable", "total", "total"), ("Grand Total", "total", "total"),
    ("Order total", "total", "total"), ("Subtotal", "subtotal", "subtotal"),
    ("Order protection", "addon", "order_protection"),
    ("Free sample: travel pouch", "sample", "free_sample"),
    ("Coupon SAVE50", "discount", "discount"), ("Notebook pack (5) × 1", "item", "item_quantity"),
    ("", "unknown", "unlabelled"), ("Something else", "unknown", "unknown"),
])
def test_classify(label: str, kind: str, canonical: str) -> None:
    lab = classify(label)
    assert (lab.kind, lab.canonical) == (kind, canonical)


def test_ambiguity_flags() -> None:
    assert classify("Other charges").ambiguous
    assert classify("").ambiguous
    assert not classify("Handling fee").ambiguous


def test_item_name_qty() -> None:
    assert item_name_qty("Notebook pack (5) × 2") == ("Notebook pack (5)", 2)
    assert item_name_qty("Delivery") is None
