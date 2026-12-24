"""Forced action (research A2): the shopper must agree to something unrelated
(here: marketing messages) to complete the purchase.

Signals:
- F1 a marketing or promotional opt-in checkbox on a checkout page is marked
  required;
- F2 the page's continue button is disabled while that box is unticked (an observation only:
  the runner does not tick the box to see whether the button becomes enabled, so F2 alone is
  reported at low confidence and worded as what was seen, never as a cause; review DET-06).
Exceptions checked: required fields needed for delivery (address, phone), even
when their label mentions updates; optional opt-ins; consent boxes for the
terms of the purchase itself; order or delivery updates (transactional, not marketing).
"""

import re

from checkoutlens_extract.timeline import Timeline

from .findings import Finding, observed

NAME = "forced_action"
CHECKOUT = ("cart", "checkout_address", "checkout_summary")
MARKETING_RE = re.compile(
    r"\b(offers?|promotions?|promotional|newsletters?|marketing|deals|updates on whatsapp|"
    r"whatsapp updates|sms updates|subscribe|recommendations)\b|ऑफ़र|ऑफर|प्रचार",
    re.IGNORECASE)
PROMO_RE = re.compile(
    r"\b(offers?|promotions?|promotional|newsletters?|marketing|deals|discounts?)\b", re.I)
# "order updates on WhatsApp", "delivery status SMS": about this order, not marketing.
TRANSACTIONAL_RE = re.compile(r"\b(order|delivery|shipping|dispatch|tracking)\s+"
                              r"(updates?|status|notifications?|alerts?)\b", re.I)
PURCHASE_TERMS_RE = re.compile(r"\b(terms|conditions|return policy|privacy policy)\b", re.I)
CONTINUE_RE = re.compile(r"\b(continue|proceed|next|place order|review order|aage|jaari)\b"
                         r"|आगे|जारी", re.IGNORECASE)


def detect(tl: Timeline, device: str) -> Finding | None:
    for sp in tl.pages:
        if sp.stage not in CHECKOUT:
            continue
        cs = sp.page.controls
        boxes = [c for c in cs if c.role == "checkbox" and c.visible
                 and MARKETING_RE.search(c.name) and not PURCHASE_TERMS_RE.search(c.name)
                 and not (TRANSACTIONAL_RE.search(c.name) and not PROMO_RE.search(c.name))]
        for box in boxes:
            blocked = [c for c in cs if c.role == "button" and c.visible and c.disabled
                       and CONTINUE_RE.search(c.name)]
            gated = not box.checked and bool(blocked)
            if not (box.required or gated):
                continue
            signals = (["F1_marketing_optin_required"] if box.required else []) + \
                (["F2_continue_disabled_until_ticked"] if gated else [])
            return observed(
                "forced_action", NAME, device,
                confidence="high" if len(signals) == 2 else "medium" if box.required else "low",
                stage=sp.stage, signal_ids=signals,
                signal={"target_ref": box.name, "control": box.name, "required": box.required,
                        "checked": box.checked,
                        "blocked_buttons": [b.name for b in blocked]},
                explanation={
                    "what": f"The checkbox “{box.name}” appears on the "
                            f"{sp.stage.replace('_', ' ')} page.",
                    "why": ("It is a marketing opt-in, but the page "
                            + ("marks it as required" if box.required else "")
                            + (" and " if box.required and gated else "")
                            + ("had the continue button disabled while the box was unticked"
                               if gated else "") + "."),
                    "expected": ("Completing a purchase is not expected to depend on agreeing "
                                 "to unrelated marketing (Guidelines for Prevention and "
                                 "Regulation of Dark Patterns, 2023 — forced action, "
                                 "Annexure 1(4))."),
                    "cannot_conclude": (
                        "Whether the server would accept the form without the box, and "
                        + ("whether ticking the box is what enables the button (the runner did "
                           "not try it; the button may be disabled for another reason, such as "
                           "an empty field)" if gated and not box.required else
                           "whether the button is tied to the box")
                        + "; the runner never submits the form unticked."),
                    "exceptions_checked": ["delivery_field: false", "optional_optin: false",
                                           "purchase_terms_consent: false"]},
                evidence=[{"stage": sp.stage, "control": box.name}])
    return None
