"""Plain names for PatternLab's demo shops: what was planted in each, in a shopper's words."""

from collections.abc import Mapping
from typing import Any

PLANTED = {
    ("drip_pricing", "on"): "A fee that shows up late",
    ("basket_sneaking", "on"): "An extra already added for you",
    ("false_urgency", "on"): "A countdown that starts again",
    ("confirm_shaming", "on"): "Wording that shames you for saying no",
    ("false_discount", "on"): "A discount the price history doesn't support",
    ("forced_action", "on"): "A newsletter you must accept to order",
    ("subscription_trap", "on"): "A plan that is hard to cancel",
    ("drip_pricing", "lookalike"): "A fee shown from the start",
    ("basket_sneaking", "lookalike"): "An extra you can choose, not ticked",
    ("false_urgency", "lookalike"): "A countdown that really runs out",
    ("confirm_shaming", "lookalike"): "A politely worded no",
    ("false_discount", "lookalike"): "A discount the price history supports",
    ("forced_action", "lookalike"): "A phone number needed for delivery",
    ("subscription_trap", "lookalike"): "A plan that is easy to cancel",
}
# Offered first on the start page: one shop per trick, then two honest ones.
FEATURED = ("base/drip_pricing-on", "base/basket_sneaking-on", "base/false_urgency-on",
            "base/confirm_shaming-on", "base/subscription_trap-on", "base/false_discount-on",
            "base/drip_pricing-lookalike", "base/false_urgency-lookalike")


def describe(patterns: Mapping[Any, str]) -> dict[str, Any]:
    """`title` for one shop, `planted` (things worth finding) and `harmless` (things that only
    look similar)."""
    planted = [PLANTED[(p, "on")] for p, v in patterns.items() if v == "on"]
    harmless = [PLANTED[(p, "lookalike")] for p, v in patterns.items() if v == "lookalike"]
    first = (planted or harmless or ["An ordinary shop with nothing planted"])[0]
    more = len(planted or harmless) - 1
    title = first + (f", and {more} more" if more > 0 else "")
    return {"title": title, "planted": planted, "harmless": harmless}
