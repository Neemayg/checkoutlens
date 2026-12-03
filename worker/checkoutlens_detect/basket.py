"""Basket sneaking (research A2): something extra added to the order without the
user's action.

Signals:
- B1 an item in the bill that the journey did not add (and is not free);
- B2 a paid add-on control (checkbox) ticked on first sight, which the journey
  never touched;
- B3 that add-on's charge is included in the total.
Exceptions checked (the guideline's proviso): free samples and ₹0 items;
add-ons the journey itself ticked; necessary fees (drip pricing covers those).
"""

from typing import Any

from checkoutlens_extract.labels import classify, item_name_qty
from checkoutlens_extract.timeline import Timeline

from .findings import Finding, not_evaluated, observed

NAME = "basket_sneaking"


def detect(tl: Timeline, device: str, intended: list[str],
           touched_controls: set[str]) -> Finding | None:
    """`intended`: item names the journey added; `touched_controls`: names of
    controls the journey checked or unchecked itself."""
    pre_ticked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sp in tl.pages:
        for c in sp.page.controls:
            if c.role not in ("checkbox", "switch") or not c.visible or c.name in seen:
                continue
            seen.add(c.name)
            paid = (c.price_paise or 0) > 0 or classify(c.name).kind == "addon"
            if c.checked and paid and c.name not in touched_controls:
                pre_ticked.append({"control": c.name, "stage": sp.stage,
                                   "price_paise": c.price_paise})
    final = tl.ledger[-1] if tl.ledger else None
    images = any(w.endswith(":prices_as_images") for w in tl.warnings)
    if final is None or final.status == "not_evaluated":
        if pre_ticked or images:
            return not_evaluated("basket_sneaking", NAME, device,
                                 "prices_as_images" if images else "bill_not_readable",
                                 signal={"pre_ticked": pre_ticked},
                                 explanation={"why": "The bill could not be read, so the "
                                              "effect of any add-on on the total is unknown."})
        return None
    intended_l = {n.lower() for n in intended}
    unintended = []
    for ln in final.lines + final.hidden_lines:
        nq = item_name_qty(ln.label) if ln.kind == "item" else None
        if nq and nq[0].lower() not in intended_l and ln.paise > 0:
            unintended.append({"item": nq[0], "qty": nq[1], "amount_paise": ln.paise})
    addon_lines = [ln for ln in final.lines + final.hidden_lines
                   if ln.kind == "addon" and ln.paise > 0]
    free_lines = [ln.label for ln in final.lines + final.hidden_lines
                  if ln.kind in ("sample", "item") and ln.paise == 0]
    signals = (["B1_item_not_added_by_user"] if unintended else []) + \
        (["B2_paid_addon_preticked"] if pre_ticked else []) + \
        (["B3_addon_charged_in_total"] if pre_ticked and addon_lines else [])
    if not signals:
        return None
    confidence = "high" if (unintended or (pre_ticked and addon_lines)) else "medium"
    first = pre_ticked[0] if pre_ticked else None
    what = (f"'{first['control']}' was already ticked when the {first['stage'].replace('_', ' ')}"
            " page loaded" + (f", and {addon_lines[0].paise / 100:,.0f} rupees for "
                              f"'{addon_lines[0].label}' is in the total." if addon_lines else ".")
            if first else f"'{unintended[0]['item']}' is in the bill but was not added.")
    return observed(
        "basket_sneaking", NAME, device, confidence=confidence,
        stage=first["stage"] if first else final.stage, signal_ids=signals,
        signal={"pre_ticked": pre_ticked, "unintended_items": unintended,
                "addon_lines": [[ln.label, ln.paise] for ln in addon_lines],
                "target_ref": [p["control"] for p in pre_ticked] + [u["item"] for u in unintended]},
        explanation={
            "what": what,
            "why": "The journey never selected this; it was present on first sight.",
            "expected": "Extra items or paid services are expected to be added only with the "
                        "user's consent (Guidelines for Prevention and Regulation of Dark "
                        "Patterns, 2023: basket sneaking).",
            "cannot_conclude": "Whether the shopper was told about it elsewhere, for example "
                               "in an earlier session; a reviewer must check.",
            "exceptions_checked": [
                "free_samples_or_zero_price: " + (", ".join(free_lines) or "none") + " excluded",
                "added_by_journey: excluded", "necessary_fees: covered by drip pricing"]},
        evidence=[{"stage": p["stage"], "control": p["control"]} for p in pre_ticked]
        + [{"stage": final.stage, "line": ln.label, "amount_paise": ln.paise}
           for ln in addon_lines]
        + [{"stage": final.stage, "item": u["item"], "amount_paise": u["amount_paise"]}
           for u in unintended])
