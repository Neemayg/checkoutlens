"""Run the detectors (v1: drip, basket, timer; v2: confirm shaming, false discount,
forced action, subscription trap) over one device's runner steps."""

from collections.abc import Callable
from typing import Any

from checkoutlens_extract.timeline import build_timeline
from checkoutlens_runner.journey import Journey

from . import (
    basket,
    confirm_shaming,
    drip,
    false_discount,
    forced_action,
    subscription_trap,
    urgency,
)
from .findings import Finding, not_evaluated


def detect_device(journey: Journey, device: str, steps: list[dict[str, Any]],
                  histories: dict[str, dict[str, Any]] | None = None,
                  target_kind: str = "patternlab") -> list[Finding]:
    """`steps`: the device run's step records ({op, stage, url, snapshot}).
    `histories`: stored price history per product SKU (false discount P2)."""
    all_snaps = [s for s in steps if s.get("op") == "snapshot" and s.get("snapshot")]
    # Account-stage snapshots come from a separate cancellation journey; the checkout
    # detectors never see them.
    snaps = [s for s in all_snaps if s.get("stage") != "account"]
    acct = [s for s in all_snaps if s.get("stage") == "account"]
    probes = [s["snapshot"]["timer_probe"] for s in steps
              if s.get("op") == "new_session_probe" and s.get("snapshot")]
    tl = build_timeline(snaps)
    intended = [i.sku for i in journey.intended_items]
    names = [_name_for_sku(snaps, sku) for sku in intended]
    touched = {s.name for s in journey.steps if s.op in ("check", "uncheck")}
    checks: list[tuple[str, Callable[[], Finding | None]]] = [
        ("drip_pricing", lambda: drip.detect(tl, device)),
        ("basket_sneaking", lambda: basket.detect(
            tl, device, [n for n in names if n], touched,
            intended_unresolved=bool(intended) and not all(names),
            qty_touched=any(s.op == "fill" and getattr(s, "role", "") == "spinbutton"
                            for s in journey.steps))),
        ("false_urgency", lambda: urgency.detect(tl, device, probes)),
        ("confirm_shaming", lambda: confirm_shaming.detect(tl, device)),
        ("false_discount", lambda: false_discount.detect(tl, device, histories, target_kind)),
        ("forced_action", lambda: forced_action.detect(tl, device)),
        ("subscription_trap",
         lambda: subscription_trap.detect(build_timeline(acct), device, target_kind)
         if acct else None),
    ]
    out: list[Finding] = []
    for pattern, check in checks:
        # One detector failing on an odd page must not lose the other results: it is
        # reported as "not evaluated" (never as a finding), with the error's type only.
        try:
            f = check()
        except Exception as e:  # noqa: BLE001
            f = not_evaluated(pattern, pattern, device, "detector_error",
                              explanation={"why": f"The check could not run on this page "
                                                  f"({type(e).__name__})."})
        if f is not None:
            out.append(f)
    return out


def _name_for_sku(snaps: list[dict[str, Any]], sku: str) -> str | None:
    """The product name for an intended SKU: the h1 of the product page whose URL ends
    with the SKU (journeys add items from their product pages)."""
    for s in snaps:
        if str(s.get("url", "")).rstrip("/").endswith("/products/" + sku):
            dom = (s.get("snapshot") or {}).get("dom")
            heads = (dom or {}).get("headings") if isinstance(dom, dict) else None
            for h in heads if isinstance(heads, list) else []:
                if isinstance(h, dict) and h.get("level") == 1 and h.get("text"):
                    return str(h["text"])
    return None
