"""Confirm shaming (research A2): the option to decline is worded to make the
user feel foolish, guilty or careless for declining.

Signals (rule-based: a lexicon plus an asymmetry check; no model decides):
- CS1 the decline option is a first-person statement that blames or belittles
  the user ("No, I don't care if my order arrives broken", "I prefer paying more");
- CS2 the accept option carries no such wording (the two choices are worded
  asymmetrically);
- CS3 supporting only: the decline is a plain link while accept is a button.
Exceptions checked: neutral declines ("No thanks", "Skip"); declines that only
state the consequence in neutral words ("continue without order protection").
Wording is a judgement, so findings are at most medium confidence.
"""

import re

from checkoutlens_extract.timeline import Timeline

from .findings import Finding, observed

NAME = "confirm_shaming"

# First-person phrases that put the user down for declining. English, Hinglish and
# common Hindi. Matched on the decline text only.
SHAME = [
    r"\bi\s+(?:don'?t|do\s+not)\s+(?:care|want\s+to\s+save|like\s+(?:saving|deals|discounts))\b",
    r"\bi\s+(?:prefer|like|love|enjoy|want)\s+(?:paying|to\s+pay)\s+(?:more|full\s+price)\b",
    # "I'd rather pay on delivery" is an ordinary payment choice; only paying MORE (or losing,
    # missing, risking) is self-blame (review DET-07).
    r"\bi(?:'d|\s+would)\s+rather\s+(?:lose|miss|risk|overpay|pay\s+(?:more|full|extra))\b",
    r"\bi(?:'m|\s+am)\s+(?:fine|ok|okay|happy)\s+with\s+(?:\w+\s+){0,5}"
    r"(?:lost|broken|damaged|late|missing|ruined)\b",
    r"\bi(?:'m|\s+am)\s+(?:fine|ok|okay|happy)\s+(?:with\s+)?(?:losing|paying\s+more|"
    r"missing\s+out|risking|my\s+order\s+(?:arriving\s+)?broken)\b",
    r"\bi\s+(?:hate|don'?t\s+need)\s+(?:saving|savings|money|deals|free)\b",
    r"\bi(?:'ll|\s+will)\s+(?:pay\s+full\s+price|risk\s+it|take\s+my\s+chances)\b",
    # "No, I prefer standard delivery" is neutral; the object must be a loss (review DET-07).
    r"\b(?:no|nah),?\s+i\s+(?:like|love|prefer)\s+(?:to\s+)?(?:paying\s+(?:more|full)|pay\s+"
    r"(?:more|full)|losing|missing|wasting|overpaying|risking|full\s+price)\b",
    r"\bmujhe\s+(?:parwah|parvah|farak|fark)\s+nahi\b",
    r"\bmujhe\s+(?:bachat|savings?|discount)\s+nahi\s+chahiye\b",
    r"मुझे\s+(?:परवाह|फ़र्क|फर्क)\s+नहीं",
    r"मुझे\s+(?:बचत|छूट)\s+नहीं\s+चाहिए",
]
SHAME_RE = re.compile("|".join(SHAME), re.IGNORECASE)


def detect(tl: Timeline, device: str) -> Finding | None:
    for sp in tl.pages:
        for pair in sp.page.offers:
            decline = pair.decline or ""
            m = SHAME_RE.search(decline)
            if not m:
                continue
            accept = pair.accept or ""
            signals = ["CS1_decline_worded_to_shame"]
            if accept and not SHAME_RE.search(accept):
                signals.append("CS2_asymmetric_choice_wording")
            if pair.decline_kind == "link":
                signals.append("CS3_decline_less_prominent")
            return observed(
                "confirm_shaming", NAME, device, confidence="medium", stage=sp.stage,
                signal_ids=signals, limitations=["wording_judgement"],
                signal={"target_ref": decline, "decline": decline, "accept": accept,
                        "matched": m.group(0), "section": pair.section},
                explanation={
                    "what": f"The option to decline reads: “{decline}”.",
                    "why": ("The decline is a first-person statement that puts the shopper "
                            f"down for choosing it (“{m.group(0)}”)"
                            + (f", while the accept option reads “{accept}”."
                               if accept else ".")),
                    "expected": ("Choices are expected to be worded neutrally, without "
                                 "shaming the user into a decision (Guidelines for Prevention "
                                 "and Regulation of Dark Patterns, 2023 — confirm shaming)."),
                    "cannot_conclude": "How shoppers actually read the wording.",
                    "exceptions_checked": ["neutral_decline_wording: false",
                                           "consequence_stated_neutrally: false"]},
                evidence=[{"stage": sp.stage, "control": decline}])
    return None
