"""Unit tests: money formatting (T1.5) and the fee engine."""

import pytest

from patternlab.catalog import PRODUCTS
from patternlab.fees import FeeConfig, compute_bill
from patternlab.money import format_inr


@pytest.mark.parametrize(
    "paise,text",
    [
        (0, "₹0"),
        (99_900, "₹999"),
        (104_800, "₹1,048"),
        (104_850, "₹1,048.50"),
        (10_480_000, "₹1,04,800"),
        (1_234_567_800, "₹1,23,45,678"),
        (-4_900, "−₹49"),
    ],
)
def test_t1_5_format_inr(paise: int, text: str) -> None:
    assert format_inr(paise) == text


def test_catalogue_is_twelve_unique_products() -> None:
    assert len(PRODUCTS) == 12
    assert len({p.sku for p in PRODUCTS}) == 12


def test_delivery_fee_below_threshold_free_above() -> None:
    cfg = FeeConfig()
    small = compute_bill([("Notebook pack (5)", 1, 19_900)], cfg)
    assert small.delivery_paise == 4_000 and small.total_paise == 23_900
    big = compute_bill([("Cotton crew T-shirt", 1, 49_900)], cfg)
    assert big.delivery_paise == 0 and big.total_paise == 49_900


def test_gst_exclusive_adds_disclosed_line() -> None:
    bill = compute_bill([("Cotton kurta", 1, 99_900)], FeeConfig(gst_mode="exclusive"))
    assert bill.gst_paise == 17_982
    assert [line.kind for line in bill.lines] == ["item", "delivery", "tax"]
    assert bill.total_paise == 99_900 + 17_982


def test_gst_inclusive_has_no_tax_line() -> None:
    bill = compute_bill([("Cotton kurta", 1, 99_900)], FeeConfig())
    assert all(line.kind != "tax" for line in bill.lines)
