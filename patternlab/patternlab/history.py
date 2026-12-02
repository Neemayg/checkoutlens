"""Simulated, timestamped 30-day price history for the false-discount scenarios.

This is PatternLab's stand-in for "our own permitted observations". It covers
the full 30-day window before the price-reduction announcement with one
observation per day, for a single product, seller and variant, so it passes
the history-sufficiency test in research §A5.
"""

from datetime import date, timedelta

from .scenarios import Variant

ANNOUNCED_ON = date(2026, 12, 1)
CURRENT_PRICE = 149_900   # ₹1,499 after the reduction
CLAIMED_PRIOR = 199_900   # ₹1,999 shown as the "was" price
SELLER_ID = "patternlab-demo-seller"
VARIANT_ID = "standard"


def daily_prices(variant: Variant) -> list[int]:
    """30 prices, oldest first, for the 30 days before ANNOUNCED_ON."""
    if variant == "on":
        # The claimed ₹1,999 was never charged in the window: ₹1,499–₹1,599.
        return [149_900 + (i % 3) * 5_000 for i in range(30)]
    if variant == "lookalike":
        # A real reduction: ₹2,199 until 10 days ago, then ₹1,999. Lowest = claimed.
        return [219_900] * 20 + [199_900] * 10
    # "off": steady ₹1,999 for the whole window. Lowest = claimed.
    return [199_900] * 30


def history(sku: str, variant: Variant) -> dict[str, object]:
    prices = daily_prices(variant)
    start = ANNOUNCED_ON - timedelta(days=30)
    return {
        "sku": sku,
        "seller_id": SELLER_ID,
        "variant_id": VARIANT_ID,
        "source": "simulated",
        "announced_on": ANNOUNCED_ON.isoformat(),
        "claimed_prior_paise": CLAIMED_PRIOR,
        "current_paise": CURRENT_PRICE,
        "observations": [
            {"date": (start + timedelta(days=i)).isoformat(), "price_paise": p}
            for i, p in enumerate(prices)
        ],
    }
