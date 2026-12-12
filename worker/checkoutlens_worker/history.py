"""Price history for the false-discount check (P2).

Only PatternLab provides one (its simulated 30-day history, the stand-in for "our own
permitted observations", research A5). For any other target kind there is none, so the
detector reports "not evaluated: insufficient_historical_price_data" instead of guessing.
"""

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any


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
