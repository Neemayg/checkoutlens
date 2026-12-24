"""Names and addresses are removed from stored page text; prices, items and offers are not
(review DET-12). Every person and address here is invented."""

import json
import time
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser

from checkoutlens_evidence import png as pnglib
from checkoutlens_extract.page import extract_page
from checkoutlens_runner import pii
from checkoutlens_runner.capture import ArtefactStore, capture_snapshot
from checkoutlens_runner.redact import REDACTED, redact_aria, redact_strings, redact_text

ADDRESSES = [
    "12 MG Road, Indiranagar, Bengaluru - 560038",
    "Flat 4B, 221 Park Street, Kolkata 700016",
    "Asha Verma, 17/3 Lajpat Nagar, New Delhi, Delhi 110024",
    "H.No. 45, 3 Gandhi Marg, Jaipur, Rajasthan - 302001",
    "B-702, Sunrise Apartments, Andheri East, Mumbai 400069",
    "Plot 9, 14 Shanti Colony, Pune, Maharashtra 411 038",
    "88 Residency Road, Bengaluru",
    "S-12, Second Floor, Green Park Extension, New Delhi 110016",
    "42, 3rd Cross Road, Koramangala, Bengaluru - 560034",
    "7 NEHRU NAGAR, INDORE, 452001",
]


@pytest.mark.parametrize("a", ADDRESSES)
def test_address_shapes_are_removed(a: str) -> None:
    out = redact_text(a)
    assert REDACTED in out, out
    for w in a.replace(",", " ").split():
        if len(w) > 3 and w.isalpha() and w not in ("Flat", "Plot"):
            assert w not in out, (w, out)


@pytest.mark.parametrize("text,gone,kept", [
    ("Deliver to: Ravi Kumar", "Ravi", "Deliver to"),
    ("Deliver to Meera Iyer", "Meera", "Deliver to"),
    ("Full name: Farhan Sheikh", "Farhan", "Full name"),
    ("Shipping address: Meera Iyer, 5 Lake View Road, Kochi 682001 Change", "Kochi", "Change"),
    ("PIN code 110001", "110001", "PIN code"),
    ("Pincode: 560 038", "560", "Pincode"),
    ("Delivering to 12 MG Road, Pune 411001. Delivery ₹40", "MG Road", "Delivery ₹40"),
    ("Address: 9 Hill Road, Mumbai 400050 Total ₹1,248", "Hill", "Total ₹1,248"),
])
def test_labelled_values_go_and_the_rest_stays(text: str, gone: str, kept: str) -> None:
    out = redact_text(text)
    assert gone not in out and kept in out, out


@pytest.mark.parametrize("t", [
    "Notebook pack (5) × 1 ₹199", "Total payable ₹1,10,001", "Total 110001", "₹560038", "Rs 560038",
    "Delivery ₹40, free on orders of ₹499 or more. Prices include GST.",
    "Delivery to your address: ₹40", "Delivery address", "Change address", "Ship to: 2-3 days",
    "Shipping to: free over ₹499", "Deliver to Home", "Free delivery by Monday, 28 Dec",
    "2 Hot Wheels Street Racer", "Pack of 4 Road Bike Bells", "Himalaya Neem Face Wash",
    "Order protection ₹29", "Handling fee ₹49", "Send me offers and updates on WhatsApp",
    "No, I don't care if my order arrives broken", "Sale ends in 04:59", "Order no. 482913",
    "Add 2 Main Course Plates, Set of 6", "Red, Blue, Green", "Name", "Recipient",
    "Deal price ₹1,499 ₹1,999 25% off", "I agree to the terms and conditions",
    "डिलीवरी ₹40", "Only 3 left in stock", "Rated 4.5 by 110001 shoppers"])
def test_evidence_text_is_untouched(t: str) -> None:
    assert redact_text(t) == t


def test_typed_values_go_wherever_the_page_repeats_them() -> None:
    known = pii.known_patterns(["Asha Verma", "Rose Villa Lane 3", "110001", "Al"])
    out = redact_text("Hi ASHA  VERMA! Sending to Rose Villa Lane 3, 110001. Pay ₹110001", known)
    assert out == f"Hi {REDACTED}! Sending to {REDACTED}, {REDACTED}. Pay ₹110001"
    assert redact_text("Al dente pasta ₹90", known) == "Al dente pasta ₹90"   # too short to match


def test_only_personal_fields_count_as_typed_values() -> None:
    assert all(map(pii.is_personal_field, ("Full name", "PIN code", "Phone (10 digits)", "पता")))
    assert not any(map(pii.is_personal_field, ("Coupon code", "Quantity", "Gift card name",
                                               "Search products", "Company name")))


def test_aria_block_names() -> None:
    aria = ('- heading "Delivery address" [level=2]\n- paragraph: Kavya Menon\n'
            '- link "Change address"\n- heading "Bill details" [level=2]\n- text: Kavya Menon\n'
            '- textbox "Full name": Kavya Menon')
    out = redact_aria(aria).split("\n")
    assert out[1] == f"- paragraph: {REDACTED}" and out[2] == '- link "Change address"'
    assert out[4] == "- text: Kavya Menon"        # outside the block: could be a product or brand
    assert out[5] == f'- textbox "Full name": {REDACTED}'


def test_hostile_text_does_not_stall_redaction() -> None:
    for t in ("A" * 60_000, "1 " + "Aa " * 20_000, "a, " * 20_000, "Deliver to: " * 5_000,
              "1 Aa, " * 10_000, "Address: " + "x " * 30_000):
        start = time.monotonic()
        redact_text(t)
        assert time.monotonic() - start < 3, t[:20]


HTML = """<!doctype html><body style="margin:0;font:16px sans-serif"><main>
<h1>Order summary</h1>
<section aria-label="Delivery address"><h2>Delivery address</h2>
<p id=who>Asha Verma</p><p id=addr>12 MG Road, Indiranagar, Bengaluru - 560038</p>
<address id=tag>Rear gate, ask for the guard</address></section>
<section><h2>Bill details</h2><table>
<tr id=item><td>Notebook pack (5) × 1</td><td>₹199</td></tr>
<tr><td>Handling fee</td><td>₹49</td></tr>
<tr id=total><td>Total payable</td><td>₹248</td></tr></table>
<label><input type=checkbox checked> Order protection ₹29</label></section></main>"""


def test_stored_snapshot_has_no_name_or_address_but_keeps_the_bill(
        browser: Browser, tmp_path: Path) -> None:
    page = browser.new_page(viewport={"width": 800, "height": 700})
    try:
        page.set_content(HTML)
        boxes: dict[str, Any] = {k: page.locator(f"#{k}").bounding_box()
                                 for k in ("who", "addr", "tag", "item", "total")}
        store = ArtefactStore(tmp_path, "r", 1, "d")
        snap = capture_snapshot(page, store, 0, ["Asha Verma"])
    finally:
        page.close()
    stored = json.dumps(snap, ensure_ascii=False) + "".join(
        f.read_text(encoding="utf-8") for f in tmp_path.rglob("*.txt"))
    for w in ("Asha", "Verma", "MG Road", "Indiranagar", "Bengaluru", "560038"):
        assert w not in stored, w
    pe = extract_page(snap)
    assert pe.total_paise == 24_800
    assert {ln.label for ln in pe.lines} >= {"Handling fee", "Notebook pack (5) × 1"}
    assert any(c.name == "Order protection ₹29" for c in pe.controls)
    im = pnglib.decode((tmp_path / snap["screenshot"]).read_bytes())

    def dark(b: dict[str, float]) -> float:
        px = [im.pixel(x, y)[:3] for x in range(int(b["x"]) + 1, int(b["x"] + min(b["width"], 60)))
              for y in range(int(b["y"]) + 1, int(b["y"] + b["height"]) - 1)]
        return sum(max(p) < 10 for p in px) / len(px)
    assert all(dark(boxes[k]) > 0.99 for k in ("who", "addr", "tag")), "address still visible"
    assert all(dark(boxes[k]) < 0.5 for k in ("item", "total")), "bill was blacked out"


def test_redacting_a_dom_extract_keeps_its_structure() -> None:
    dom = {"amounts": [{"label": "Total payable", "amount_text": "₹248", "box": [1, 2, 3, 4]}],
           "headings": [{"text": "Deliver to Meera Iyer", "level": 2}]}
    out = redact_strings(dom)
    assert out["amounts"] == dom["amounts"] and "Meera" not in out["headings"][0]["text"]
