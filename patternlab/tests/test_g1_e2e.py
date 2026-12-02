"""T1.1: a real browser reaches /checkout/summary on desktop and mobile, using
role- and label-based locators (which also checks the markup is accessible).
Also checks the clean-store property: the total at the summary equals the cart
total and no new bill line appears between cart and summary."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

SYNTH = json.loads(
    (Path(__file__).resolve().parents[2] / "tests/fixtures/synthetic_data.json").read_text()
)["values"]

DEVICES = {
    "desktop": {"viewport": {"width": 1366, "height": 800}},
    "mobile": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
}


def _bill_rows(page: Page) -> list[str]:
    return page.locator("table.bill tr").all_inner_texts()


@pytest.mark.parametrize("device", list(DEVICES))
def test_t1_1_reaches_summary(serve: Callable[..., str], device: str) -> None:
    base = serve("test")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(locale="en-IN", timezone_id="Asia/Kolkata",
                                  service_workers="block", accept_downloads=False,
                                  **DEVICES[device])  # type: ignore[arg-type]
        page = ctx.new_page()
        page.goto(base + "/")
        page.get_by_role("link", name="Notebook pack (5)").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Notebook pack (5)")
        expect(page.get_by_test_id("fee-disclosure")).to_contain_text("Delivery ₹40")
        page.get_by_role("button", name="Add to cart").click()

        expect(page).to_have_url(base + "/cart")
        expect(page.get_by_test_id("cart-count")).to_have_text("1")
        cart_rows = _bill_rows(page)
        cart_total = page.get_by_test_id("total").inner_text()
        assert cart_total == "₹239"
        page.get_by_role("link", name="Checkout").click()

        page.get_by_label("Full name").fill(SYNTH["names"][0])
        page.get_by_label("Phone number").fill(SYNTH["phones"][0])
        page.get_by_label("Address").fill(SYNTH["address_lines"][0])
        page.get_by_label("Pincode").fill(SYNTH["pincodes"][0])
        page.get_by_role("button", name="Continue").click()

        expect(page).to_have_url(base + "/checkout/summary")
        expect(page.get_by_role("heading", level=1)).to_have_text("Order summary")
        assert page.get_by_test_id("total").inner_text() == cart_total
        assert _bill_rows(page) == cart_rows  # no surprise lines in the clean store
        browser.close()


def test_address_validation_shows_accessible_errors(serve: Callable[..., str]) -> None:
    base = serve("test")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(base + "/products/pl-bottle-01")
        page.get_by_role("button", name="Add to cart").click()
        page.goto(base + "/checkout/address")
        page.get_by_label("Pincode").fill("12")
        page.get_by_role("button", name="Continue").click()
        expect(page.get_by_label("Pincode")).to_have_attribute("aria-invalid", "true")
        expect(page.get_by_text("Enter a 6-digit pincode.")).to_be_visible()
        expect(page).to_have_url(base + "/checkout/address")
        browser.close()
