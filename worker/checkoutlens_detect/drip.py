"""Drip pricing (research A1): a mandatory price element first shown after the
first price-display step, with no earlier disclosure.

Signals:
- D1 a mandatory line (fee, delivery, tax or unlabelled amount) first appears
  after the product page and was not disclosed earlier;
- D2 the total rose by more than the lines shown explain (unexplained delta);
- D3 an earlier page said there were no other fees (recorded with D1).
Exceptions checked: an earlier visible disclosure that names the fee with its
amount (then no finding); a vague or hidden earlier mention (then a
low-confidence observation, "disclosure_vague"); user-chosen add-ons and free
items are not mandatory lines (basket sneaking covers add-ons).
"""

import re
from typing import Any

from checkoutlens_extract.labels import mentions, says_no_other_fees
from checkoutlens_extract.money import find_amounts
from checkoutlens_extract.page import Line
from checkoutlens_extract.timeline import STAGE_ORDER, Timeline, line_key

from .findings import Finding, not_evaluated, observed

NAME = "drip_pricing"
MANDATORY = {"fee", "delivery", "tax", "unknown"}
# A breakdown line for tax already inside the price is not an added charge (review DET-02).
INCLUDED_RE = re.compile(r"\b(incl\.?|included|inclusive|incl of)\b", re.I)
# Rounding and display noise: an unexplained change under ₹1 is not reported.
D2_MIN_PAISE = 100
EXPECTED = ("Mandatory price elements are expected to be shown upfront (Guidelines for "
            "Prevention and Regulation of Dark Patterns, 2023: drip pricing, Annexure 1(8)).")


def _disclosure(tl: Timeline, line: Line, before: str) -> tuple[str, list[str]]:
    """'explicit', 'vague' or 'none', and the texts found, on pages before `before`."""
    found_vague, texts = False, []
    limit = STAGE_ORDER.index(before)
    for sp in tl.pages:
        if STAGE_ORDER.index(sp.stage) >= limit:
            continue
        candidates = [{"text": t, "visible": True} for t in sp.page.disclosures] + \
            list(sp.page.fee_texts)
        for c in candidates:
            text = str(c["text"])
            if not mentions(text, line.canonical):
                continue
            amounts = {a.paise for _, a in find_amounts(text) if a is not None}
            if c["visible"] and line.paise in amounts:
                return "explicit", [text]
            found_vague = True
            texts.append(text + ("" if c["visible"] else " [hidden until hovered/expanded]"))
    return ("vague" if found_vague else "none"), texts


def detect(tl: Timeline, device: str) -> Finding | None:
    if not tl.ledger:
        if "checkout_summary:bill_not_found" in tl.warnings:
            return not_evaluated("drip_pricing", NAME, device, "bill_not_found",
                                 explanation={"why": "The checkout summary was captured, but "
                                              "no price breakdown could be read from it (it may "
                                              "be drawn in a way this check cannot read), so "
                                              "price changes could not be compared."})
        return None
    if any(e.status == "not_evaluated" and any(
            w == f"{e.stage}:prices_as_images" for w in tl.warnings) for e in tl.ledger):
        return not_evaluated("drip_pricing", NAME, device, "prices_as_images",
                             explanation={"why": "Amounts on the bill are drawn as images, so "
                                          "prices can't be read."})
    final = tl.ledger[-1]
    missing_total = any(w.endswith(":missing_total") for w in tl.warnings)
    late: list[dict[str, Any]] = []
    first_bill = tl.ledger[0].stage
    for ln in final.lines + final.hidden_lines:
        if ln.kind not in MANDATORY or ln.paise <= 0 or INCLUDED_RE.search(ln.label or ""):
            continue
        seen_at = tl.first_seen.get(line_key(ln), final.stage)
        if STAGE_ORDER.index(seen_at) <= STAGE_ORDER.index("pdp"):
            continue
        kind, texts = _disclosure(tl, ln, seen_at)
        if kind == "explicit":
            continue
        late.append({"label": ln.label or "(no label)", "canonical": ln.canonical,
                     "amount_paise": ln.paise, "first_seen_stage": seen_at, "disclosure": kind,
                     "earlier_texts": texts, "visible": ln.visible,
                     "ambiguous_label": ln.ambiguous_label,
                     "on_first_bill_page": seen_at == first_bill})
    unexplained = [c for c in tl.total_changes if c["unexplained_paise"] >= D2_MIN_PAISE]
    if not late and not unexplained:
        return None
    no_other_fees = [t for sp in tl.pages if sp.stage == "pdp"
                     for t in sp.page.disclosures + [x["text"] for x in sp.page.fee_texts]
                     if says_no_other_fees(str(t))]
    signals = (["D1_late_mandatory_line"] if late else []) + \
        (["D2_unexplained_total_increase"] if unexplained else []) + \
        (["D3_contradicts_no_other_fees"] if late and no_other_fees else [])
    limitations = []
    confidence = "high"
    if any(x["disclosure"] == "vague" for x in late) and all(
            x["disclosure"] == "vague" for x in late):
        limitations.append("disclosure_vague")
        confidence = "low"
    if missing_total:
        limitations.append("no_total_shown")
        confidence = "low"
    # A fee first shown on the first page that has a bill (usually the cart) is common practice;
    # it is still reported for review, but at low confidence (review DET-02).
    if late and not unexplained and all(x["on_first_bill_page"] for x in late):
        limitations.append("first_shown_on_first_bill_page")
        confidence = "low"
    if confidence == "high" and any(x["ambiguous_label"] or not x["visible"] for x in late):
        confidence = "medium"
        if any(not x["visible"] for x in late):
            limitations.append("line_collapsed_until_expanded")
        if any(x["ambiguous_label"] for x in late):
            limitations.append("label_unclear")
    first = late[0] if late else None
    what = (f"A {first['amount_paise'] / 100:,.0f} rupee line '{first['label']}' appears at "
            f"{first['first_seen_stage'].replace('_', ' ')}." if first else
            "The total rose by more than the listed lines explain.")
    ledger = [{"stage": e.stage, "total_paise": e.total_paise, "status": e.status}
              for e in tl.ledger]
    return observed(
        "drip_pricing", NAME, device, confidence=confidence,
        stage=first["first_seen_stage"] if first else final.stage, signal_ids=signals,
        limitations=limitations,
        signal={"late_lines": late, "unexplained_changes": unexplained, "ledger": ledger,
                "target_ref": [x["canonical"] for x in late]},
        explanation={
            "what": what,
            "why": ("The line was not on earlier pages and no earlier text disclosed it with "
                    "its amount." if first and first["disclosure"] == "none" else
                    "Earlier pages mentioned this charge only vaguely or in hidden text."
                    if first else "See the ledger of totals by stage."),
            "expected": EXPECTED,
            "cannot_conclude": "Whether the charge is mandatory for every order, and why it "
                               "was added; a reviewer must check the full context.",
            "exceptions_checked": [
                "earlier_disclosure_with_amount: " + ("none found" if late else "n/a"),
                "user_selected_addon: excluded (add-ons are not mandatory lines)",
                "free_items: excluded", "no_other_fees_statement: "
                + ("present earlier" if no_other_fees else "not found")]},
        evidence=[{"stage": x["first_seen_stage"], "line": x["label"],
                   "amount_paise": x["amount_paise"]} for x in late])
