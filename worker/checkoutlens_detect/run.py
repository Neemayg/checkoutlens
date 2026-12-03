"""Run the v1 detectors over one device's runner steps."""

from typing import Any

from checkoutlens_extract.timeline import build_timeline
from checkoutlens_runner.journey import Journey

from . import basket, drip, urgency
from .findings import Finding


def detect_device(journey: Journey, device: str, steps: list[dict[str, Any]]) -> list[Finding]:
    """`steps`: the device run's step records ({op, stage, url, snapshot})."""
    snaps = [s for s in steps if s.get("op") == "snapshot" and s.get("snapshot")]
    probes = [s["snapshot"]["timer_probe"] for s in steps
              if s.get("op") == "new_session_probe" and s.get("snapshot")]
    tl = build_timeline(snaps)
    intended = [i.sku for i in journey.intended_items]
    names = [_name_for_sku(snaps, sku) for sku in intended]
    touched = {s.name for s in journey.steps if s.op in ("check", "uncheck")}
    out = [drip.detect(tl, device), basket.detect(tl, device, [n for n in names if n], touched),
           urgency.detect(tl, device, probes)]
    return [f for f in out if f is not None]


def _name_for_sku(snaps: list[dict[str, Any]], sku: str) -> str | None:
    """The product name for an intended SKU: the h1 of the product page whose URL ends
    with the SKU (journeys add items from their product pages)."""
    for s in snaps:
        if str(s.get("url", "")).rstrip("/").endswith("/products/" + sku):
            heads = s["snapshot"].get("dom", {}).get("headings", [])
            h1 = next((h["text"] for h in heads if h["level"] == 1), None)
            if h1:
                return str(h1)
    return None
