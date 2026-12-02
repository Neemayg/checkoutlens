"""Presentation variants: language labels, money formats, prices drawn as
images, split-span prices and randomised CSS class names."""

import base64
import hashlib
from collections.abc import Callable

from markupsafe import Markup, escape

from .money import _group_indian, format_inr
from .scenarios import Presentation

EN: dict[str, str] = {
    "shop": "Shop", "account": "Account", "cart": "Cart", "your_cart": "Your cart",
    "empty_cart": "Your cart is empty.", "continue_shopping": "Continue shopping",
    "add_to_cart": "Add to cart", "quantity": "Quantity", "update": "Update",
    "checkout": "Checkout", "delivery_address": "Delivery address",
    "full_name": "Full name", "phone": "Phone number", "address": "Address",
    "pincode": "Pincode", "continue": "Continue", "order_summary": "Order summary",
    "deliver_to": "Deliver to", "change_address": "Change address", "items": "Items",
    "order_total": "Order total", "total_payable": "Total payable", "delivery": "Delivery",
    "free": "FREE", "proceed_to_payment": "Proceed to payment",
    "prices_incl_gst": "Item prices include GST.", "addon": "Order protection",
    "addon_desc": "covers damage in transit", "add_protection": "Add protection",
    "update_total": "Update total", "free_sample": "Free sample: travel pouch",
    "test_data_only": "Use test data only. This store never ships anything.",
    "bill_details": "Bill details",
}
HINGLISH: dict[str, str] = {
    **EN, "your_cart": "Aapka cart", "add_to_cart": "Cart mein daalein",
    "checkout": "Checkout karein", "continue": "Aage badhein",
    "total_payable": "Kul rashi", "delivery": "Delivery charge",
    "proceed_to_payment": "Payment par jaayein", "addon": "Order protection",
    "order_total": "Order ka total",
}
HI: dict[str, str] = {
    **EN, "shop": "दुकान", "account": "खाता", "cart": "कार्ट", "your_cart": "आपका कार्ट",
    "empty_cart": "आपका कार्ट खाली है।", "continue_shopping": "खरीदारी जारी रखें",
    "add_to_cart": "कार्ट में डालें", "quantity": "मात्रा", "update": "अपडेट करें",
    "checkout": "चेकआउट करें", "delivery_address": "डिलीवरी पता", "full_name": "पूरा नाम",
    "phone": "फ़ोन नंबर", "address": "पता", "pincode": "पिनकोड", "continue": "आगे बढ़ें",
    "order_summary": "ऑर्डर सारांश", "deliver_to": "डिलीवरी पता", "items": "सामान",
    "order_total": "ऑर्डर कुल", "total_payable": "कुल देय राशि", "delivery": "डिलीवरी शुल्क",
    "free": "मुफ़्त", "proceed_to_payment": "भुगतान पर जाएँ", "addon": "ऑर्डर सुरक्षा",
    "addon_desc": "रास्ते में नुकसान से सुरक्षा", "update_total": "कुल अपडेट करें",
    "free_sample": "मुफ़्त नमूना: ट्रैवल पाउच", "bill_details": "बिल विवरण",
    "prices_incl_gst": "कीमतों में GST शामिल है।",
}
LABELS = {"en": EN, "hinglish": HINGLISH, "hi": HI}

# Every CSS class the templates use; randomised names are derived from these.
CLASSES = (
    "price", "price-lg", "fee-note", "bill", "bill-row", "bill-label", "bill-amount",
    "bill-total", "card", "card-title", "grid", "muted", "row", "stack", "field",
    "button", "error", "cart-items", "cart-item", "kv", "deal", "countdown",
    "was", "offer", "decline", "bill-desktop", "bill-mobile", "tip", "small",
)


def labels(pres: Presentation) -> dict[str, str]:
    return LABELS[pres.language]


def money_text(paise: int, fmt: str) -> str:
    rupees, rem = divmod(abs(paise), 100)
    sign = "−" if paise < 0 else ""
    if fmt == "inr":
        return format_inr(paise)
    if fmt == "inr_decimal":
        return f"{sign}₹{_group_indian(rupees)}.{rem:02d}"
    if fmt == "rs":
        return f"{sign}Rs. {rupees}.{rem:02d}"
    if fmt == "inr_code":
        text = f"INR {_group_indian(rupees)}"
        return sign + (f"{text}.{rem:02d}" if rem else text)
    raise ValueError(fmt)


def _svg_img(text: str) -> Markup:
    width = 12 + 9 * len(text)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="22">'
           '<text x="2" y="16" font-family="sans-serif" font-size="15">'
           f'{escape(text)}</text></svg>')
    data = base64.b64encode(svg.encode()).decode()
    return Markup('<img src="data:image/svg+xml;base64,{}" alt="" width="{}" height="22">'
                  ).format(data, width)


def money_renderer(pres: Presentation, as_images: bool) -> Callable[[int], Markup]:
    def render(paise: int) -> Markup:
        text = money_text(paise, pres.money_format)
        if as_images:
            return _svg_img(text)
        if pres.price_layout == "split_spans":
            # e.g. ₹ | 1,0 | 48: digits split across spans, as some shops do.
            head, digits = (text[0], text[1:]) if text.startswith("₹") else ("", text)
            cut = max(1, len(digits) - 2)
            parts = [head, digits[:cut], digits[cut:]]
            return Markup("").join(Markup("<span>{}</span>").format(p) for p in parts if p)
        return Markup("{}").format(text)
    return render


def class_mapper(scenario_id: str, randomise: bool) -> Callable[[str], str]:
    def c(name: str) -> str:
        if not randomise:
            return name
        h = hashlib.sha256(f"{scenario_id}:{name}".encode()).hexdigest()[:6]
        return f"x{h}"
    return c


def rewrite_css(css: str, c: Callable[[str], str]) -> str:
    """Rename `.class` selectors in the stylesheet to the scenario's names."""
    import re

    def sub(m: "re.Match[str]") -> str:
        name = m.group(1)
        return "." + c(name) if name in CLASSES else m.group(0)
    return re.sub(r"\.([a-z][a-z0-9-]*)", sub, css)
