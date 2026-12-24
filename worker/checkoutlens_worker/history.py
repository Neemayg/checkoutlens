"""Price history for the false-discount check (P2).

Only PatternLab provides one (its simulated 30-day history, the stand-in for "our own
permitted observations", research A5). For any other target kind there is none, so the
detector reports "not evaluated: insufficient_historical_price_data" instead of guessing.
"""

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from checkoutlens_runner.journey import Journey

PRODUCT_RE = re.compile(r"/products/([A-Za-z0-9_-]+)")


def viewed_skus(journey: Journey) -> list[str]:
    """Every product whose page the journey opens. The discount check looks at all of them, so
    the item that is finally bought is not enough."""
    urls = [m.group(1) for s in journey.steps if s.op == "goto" and s.url
            and (m := PRODUCT_RE.search(s.url))]
    return list(dict.fromkeys(urls + [i.sku for i in journey.intended_items]))


def _urllib_fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=10) as r:  # noqa: S310  (own PatternLab URL)
        return str(r.read().decode())


def patternlab_histories(base_url: str, skus: list[str], kind: str,
                         fetch: Callable[[str], str] | None = None) -> dict[str, dict[str, Any]]:
    """`fetch` lets a worker without a route to PatternLab (the browser is in its own
    container) read the history through that browser, behind the same egress proxy."""
    if kind != "patternlab":
        return {}
    get = fetch or _urllib_fetch
    out: dict[str, dict[str, Any]] = {}
    for sku in skus:
        try:
            out[sku] = json.loads(get(f"{base_url.rstrip('/')}/__history/{sku}.json"))
        except (urllib.error.URLError, ValueError, OSError, RuntimeError):
            continue
    return out
