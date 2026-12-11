"""Price history for the false-discount check (P2).

Only PatternLab provides one (its simulated 30-day history, the stand-in for "our own
permitted observations", research A5). For any other target kind there is none, so the
detector reports "not evaluated: insufficient_historical_price_data" instead of guessing.
"""

import json
import urllib.error
import urllib.request
from typing import Any


def patternlab_histories(base_url: str, skus: list[str], kind: str) -> dict[str, dict[str, Any]]:
    if kind != "patternlab":
        return {}
    out: dict[str, dict[str, Any]] = {}
    for sku in skus:
        try:
            with urllib.request.urlopen(  # noqa: S310  (the run's own PatternLab base URL)
                    f"{base_url.rstrip('/')}/__history/{sku}.json", timeout=10) as r:
                out[sku] = json.load(r)
        except (urllib.error.URLError, ValueError, OSError):
            continue
    return out
