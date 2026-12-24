"""Basket sneaking (research A2): something extra added to the order without the
user's action.

Signals:
- B1 an item in the bill that the journey did not add (and is not free);
- B2 a paid add-on control (checkbox) ticked on first sight, which the journey
  never touched;
- B3 that add-on's charge is included in the total.
- B4 an item's quantity higher at a later bill than at an earlier one, when the journey never
  changed a quantity.
Exceptions checked (the guideline's proviso): free samples and ₹0 items;
add-ons the journey itself ticked; necessary fees (drip pricing covers those).

Review DET-05: intended items are matched after dropping a variant suffix (a cart line
"Cotton Shirt (Blue, M)" matches the product "Cotton Shirt"; "Notebook Cover" does not match
"Notebook"); if the intended names could not be
read from the product pages, B1 is NOT evaluated instead of reporting every line as unintended.
"""

import re
from typing import Any

from checkoutlens_extract.labels import classify, item_name_qty
from checkoutlens_extract.timeline import Timeline

from .findings import Finding, not_evaluated, observed

NAME = "basket_sneaking"


def _norm(name: str) -> str:
    """Lower case; drop a variant suffix ("(Blue, M)", "- Blue"); keep letters and digits."""
    base = re.split(r"\s[-–—]\s|,|[(\[]", name.lower(), maxsplit=1)[0]
    return re.sub(r"[^a-z0-9]+", " ", base).strip()


def _is_intended(cart_name: str, intended_norm: list[str]) -> bool:
    """Equal after normalisation. A longer name ("Notebook Cover" for "Notebook") is a different
    product, so containment alone is not enough."""
    return _norm(cart_name) in {i for i in intended_norm if i}


def detect(tl: Timeline, device: str, intended: list[str],
           touched_controls: set[str], intended_unresolved: bool = False,
           qty_touched: bool = False) -> Finding | None:
    """`intended`: item names the journey added; `touched_controls`: names of
    controls the journey checked or unchecked itself; `intended_unresolved`: the journey added
    items whose names could not be read, so "not added by the user" cannot be judged;
    `qty_touched`: the journey itself set a quantity."""
    pre_ticked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sp in tl.pages:
        for c in sp.page.controls:
            if c.role not in ("checkbox", "switch") or not c.visible or c.name in seen:
                continue
            seen.add(c.name)
            # A price of 0 (or "free") is not paid; an add-on-looking control with no price is.
            paid = (c.price_paise or 0) > 0 or (
                c.price_paise is None and classify(c.name).kind == "addon")
            if c.checked and paid and c.name not in touched_controls:
                pre_ticked.append({"control": c.name, "stage": sp.stage,
                                   "price_paise": c.price_paise})
    final = tl.ledger[-1] if tl.ledger else None
    if final is None and "checkout_summary:bill_not_found" in tl.warnings:
        return not_evaluated("basket_sneaking", NAME, device, "bill_not_found",
                             signal={"pre_ticked": pre_ticked},
                             explanation={"why": "The checkout summary was captured but no bill "
                                          "could be read from it, so added items and add-on "
                                          "charges could not be checked."})
    images = any(w.endswith(":prices_as_images") for w in tl.warnings)
    if final is None or final.status == "not_evaluated":
        if pre_ticked or images:
            return not_evaluated("basket_sneaking", NAME, device,
                                 "prices_as_images" if images else "bill_not_readable",
                                 signal={"pre_ticked": pre_ticked},
                                 explanation={"why": "The bill could not be read, so the "
                                              "effect of any add-on on the total is unknown."})
        return None
    intended_n = [_norm(n) for n in intended]
    unintended = []
    for ln in final.lines + final.hidden_lines:
        nq = item_name_qty(ln.label) if ln.kind == "item" else None
        if (nq and not intended_unresolved and not _is_intended(nq[0], intended_n)
                and ln.paise > 0):
            unintended.append({"item": nq[0], "qty": nq[1], "amount_paise": ln.paise})
    more: list[dict[str, Any]] = []
    if not qty_touched:
        for d in tl.cart_diffs:
            for name, before, after in d.qty_changed:
                if after > before:
                    more.append({"item": name, "from_qty": before, "to_qty": after,
                                 "from_stage": d.from_stage, "to_stage": d.to_stage})
    addon_lines = [ln for ln in final.lines + final.hidden_lines
                   if ln.kind == "addon" and ln.paise > 0]
    free_lines = [ln.label for ln in final.lines + final.hidden_lines
                  if ln.kind in ("sample", "item") and ln.paise == 0]
    signals = (["B1_item_not_added_by_user"] if unintended else []) + \
        (["B2_paid_addon_preticked"] if pre_ticked else []) + \
        (["B3_addon_charged_in_total"] if pre_ticked and addon_lines else []) + \
        (["B4_quantity_increased"] if more else [])
    if not signals:
        if intended_unresolved:   # the one check we could not make: say so, not "nothing found"
            return not_evaluated("basket_sneaking", NAME, device, "intended_items_not_resolved",
                                 explanation={"why": "The names of the items the journey added "
                                              "could not be read from the product pages, so "
                                              "items in the bill cannot be compared with them."})
        return None
    confidence = "high" if (unintended or (pre_ticked and addon_lines)) else "medium"
    first = pre_ticked[0] if pre_ticked else None
    qty_what = (f"The quantity of '{more[0]['item']}' went from {more[0]['from_qty']} to "
                f"{more[0]['to_qty']} between the {more[0]['from_stage'].replace('_', ' ')} and "
                f"the {more[0]['to_stage'].replace('_', ' ')} pages.") if more else ""
    what = (f"'{first['control']}' was already ticked when the {first['stage'].replace('_', ' ')}"
            " page loaded" + (f", and {addon_lines[0].paise / 100:,.0f} rupees for "
                              f"'{addon_lines[0].label}' is in the total." if addon_lines else ".")
            if first else f"'{unintended[0]['item']}' is in the bill but was not added."
            if unintended else qty_what)
    return observed(
        "basket_sneaking", NAME, device, confidence=confidence,
        stage=first["stage"] if first else final.stage, signal_ids=signals,
        signal={"pre_ticked": pre_ticked, "unintended_items": unintended,
                "quantity_increases": more,
                "addon_lines": [[ln.label, ln.paise] for ln in addon_lines],
                "target_ref": [p["control"] for p in pre_ticked] + [u["item"] for u in unintended]
                + [m["item"] for m in more]},
        explanation={
            "what": what,
            "why": ("The journey never selected this; it was present on first sight."
                    if first or unintended else
                    "The journey did not change a quantity between these pages."),
            "expected": "Extra items or paid services are expected to be added only with the "
                        "user's consent (Guidelines for Prevention and Regulation of Dark "
                        "Patterns, 2023: basket sneaking, Annexure 1(2)).",
            "cannot_conclude": "Whether the shopper was told about it elsewhere, for example "
                               "in an earlier session; a reviewer must check.",
            "exceptions_checked": [
                "free_samples_or_zero_price: " + (", ".join(free_lines) or "none") + " excluded",
                "added_by_journey: excluded", "necessary_fees: covered by drip pricing"]},
        evidence=[{"stage": p["stage"], "control": p["control"]} for p in pre_ticked]
        + [{"stage": final.stage, "line": ln.label, "amount_paise": ln.paise}
           for ln in addon_lines]
        + [{"stage": final.stage, "item": u["item"], "amount_paise": u["amount_paise"]}
           for u in unintended]
        + [{"stage": m["to_stage"], "item": m["item"], "from_qty": m["from_qty"],
            "to_qty": m["to_qty"]} for m in more])
