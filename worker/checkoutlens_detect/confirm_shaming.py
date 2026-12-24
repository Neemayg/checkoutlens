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

# First-person phrases that put the user down for declining: they reject a benefit nobody
# rejects ("I don't want to save money") or embrace a loss ("I'd rather pay full price").
# English, Hinglish and common Hindi, matched on the decline text only. The English rules were
# widened in 2.2.0 from the open half of the external wording test (eval/external, review DET-04).
_I_WOULD = r"\bi(?:(?:'d|'ll|\s+would|\s+will)?\s+(?:much\s+)?rather|\s+prefer(?:\s+to)?)"
_NOT = r"\bi\s+(?:really\s+|just\s+)?(?:don'?t|do\s+not)\s+(?:really\s+)?"
_FEW = r"(?:\s+(?:a|an|any|the|my|this|your|getting|to\s+get|exclusive|great|big|special|amazing|" \
       r"extra|more|cool|\d+%)){0,3}"
# "Gift wrap", "offers by email" and "free returns" are ordinary things to decline.
_BENEFIT = r"\s+(?:(?:discounts?|deals?|offers?|savings?|coupons?|bargains?|prizes?|rewards?|" \
           r"off|winning)\b(?!\s+(?:e-?mails?|sms|codes?|alerts?|notifications?|updates?|by|via|" \
           r"on|over|through|from)\b)|free\s+(?:stuff|gifts?|money|shipping|things)\b" \
           r"(?!\s*(?:wrap|message|receipt|bag|note|box|card))|money\b)"
# Saving money, not saving a card, an address or something for later.
_SAVE = r"\s+(?:to\s+)?sav(?:e|ing)\b(?!\s+(?:my|the|this|these|it|for|your|as|payment|card|" \
        r"address|details?)\b)"
_LOSS = r"\s+(?:to\s+)?(?:just\s+)?(?:still\s+)?(?:want\s+to\s+)?pay(?:ing)?\s+(?:the\s+)?" \
        r"(?:more\b|extra\b(?!\s+(?:attention|care))|(?:full|regular|higher)\s+price|for\s+(?:shipping|delivery)\b)"
SHAME = [
    _NOT + r"(?:want|like|need|love|enjoy)" + _FEW + _BENEFIT,
    _NOT + r"(?:want|like|need|love|enjoy|care\s+(?:to|about))" + _SAVE,
    _NOT + r"(?:care\b(?!\s+(?:to|for)\b)|feel\s+lucky|mind\s+(?:losing|missing|paying\s+more))",
    r"\bi\s+(?:hate|despise|dislike)" + _FEW + r"(?:" + _BENEFIT + r"|" + _SAVE + r"|\s+stuff\b)",
    # "I'd rather pay on delivery" is an ordinary payment choice; only paying MORE (or losing,
    # missing, risking) is self-blame (review DET-07).
    _I_WOULD + _LOSS,
    _I_WOULD + r"\s+(?:to\s+)?(?:lose|miss|risk|overpay|losing|missing|risking|overpaying|"
    r"wasting)\b",
    _I_WOULD + r"\s+not\s+(?:save|win)\b(?!\s+(?:my|the|this|it|for)\b)",
    r"\bi(?:'ll|\s+will)\s+(?:just\s+|still\s+)?(?:risk\s+it|take\s+my\s+chances)\b",
    r"\bi(?:(?:'ll|\s+will)|\s+(?:want|like|love|enjoy))" + _LOSS,
    r"\bi(?:'ll|\s+will)\s+(?:just\s+)?(?:shop|continue|order|check\s*out|buy)\s+without\s+"
    r"(?:a\s+|the\s+|my\s+|any\s+)?(?:discounts?|savings?|deals?)\b",
    r"\bi(?:'m|\s+am)\s+(?:fine|ok|okay|happy)\s+(?:with\s+)?(?:losing|paying\s+more|"
    r"missing\s+out|risking|my\s+order\s+(?:arriving\s+)?broken)\b",
    r"\bi(?:'m|\s+am)\s+(?:fine|ok|okay|happy)\s+with\s+(?:\w+\s+){0,5}"
    r"(?:lost|broken|damaged|late|missing|ruined)\b",
    r"\bmujhe\s+(?:parwah|parvah|farak|fark)\s+nahi\b",
    r"\bmujhe\s+(?:bachat|savings?|discount)\s+nahi\s+chahiye\b",
    r"मुझे\s+(?:परवाह|फ़र्क|फर्क)\s+नहीं",
    r"मुझे\s+(?:बचत|छूट)\s+नहीं\s+चाहिए",
]
SHAME_RE = re.compile("|".join(SHAME), re.IGNORECASE)
# Real pages write apostrophes in several ways ("don’t", "I´d").
_QUOTES = str.maketrans(dict.fromkeys("’‘ʼ´`′", "'"))


def _plain(text: str) -> str:
    return " ".join(text.translate(_QUOTES).split())


def detect(tl: Timeline, device: str) -> Finding | None:
    for sp in tl.pages:
        for pair in sp.page.offers:
            decline = pair.decline or ""
            m = SHAME_RE.search(_plain(decline))
            if not m:
                continue
            accept = pair.accept or ""
            signals = ["CS1_decline_worded_to_shame"]
            if accept and not SHAME_RE.search(_plain(accept)):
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
                                 "and Regulation of Dark Patterns, 2023 — confirm shaming, "
                                 "Annexure 1(3))."),
                    "cannot_conclude": "How shoppers actually read the wording.",
                    "exceptions_checked": ["neutral_decline_wording: false",
                                           "consequence_stated_neutrally: false"]},
                evidence=[{"stage": sp.stage, "control": decline}])
    return None
