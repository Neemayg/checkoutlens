"""Bill-line label dictionary (English, Hinglish and common Hindi terms).

Built from general Indian e-commerce vocabulary. Note on evaluation honesty:
the same person also wrote PatternLab's held-out Hindi/Hinglish and label-
synonym families, so held-out results for those families will flatter the
extractor somewhat (roadmap risk U-R6).
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Kind = Literal["item", "subtotal", "delivery", "fee", "tax", "discount", "addon", "sample",
               "total", "unknown"]

# Ordered: the first matching rule wins (so "total" is checked after more specific kinds).
RULES: tuple[tuple[Kind, str, str], ...] = (
    ("item", "item_quantity", r"(?:×|\bx|\bqty:?)\s*\d+\s*$"),
    ("sample", "free_sample", r"\bfree (?:sample|gift)\b|मुफ़्त नमूना|muft sample"),
    ("addon", "order_protection", r"\border protection\b|\bprotection plan\b|ऑर्डर सुरक्षा"),
    ("addon", "insurance", r"\binsurance\b|\bwarranty\b|\bextended warranty\b"),
    ("addon", "donation", r"\bdonat(?:e|ion)\b"),
    ("addon", "tip", r"\btip\b"),
    ("addon", "gift_wrap", r"\bgift ?wrap"),
    ("discount", "discount",
     r"\bdiscount\b|\bcoupon\b|\bsavings?\b|\byou save\b|\boffer applied\b|छूट"),
    ("tax", "gst", r"\b(?:gst|igst|cgst|sgst|tax|taxes)\b|जीएसटी"),
    ("delivery", "delivery",
     r"\bdelivery\b|\bshipping\b|\bdispatch\b|डिलीवरी|\bdelivery charges?\b"),
    ("fee", "handling_fee", r"\bhandling\b"),
    ("fee", "packaging_fee", r"\bpackag(?:ing|e)\b|\bpacking\b"),
    ("fee", "convenience_fee", r"\bconvenience\b|suvidha"),
    ("fee", "platform_fee", r"\bplatform\b"),
    ("fee", "service_fee", r"\bservice (?:fee|charge)\b"),
    ("fee", "surge_fee", r"\bsurge\b|\bpeak\b|\brain fee\b|\blate night\b"),
    ("fee", "small_cart_fee", r"\bsmall (?:cart|order)\b"),
    ("fee", "processing_fee", r"\bprocessing\b"),
    ("fee", "other_charges", r"\bother charges?\b|\bmisc"),
    ("fee", "fee", r"\bfee\b|\bcharges?\b|शुल्क|\bshulk\b"),
    ("subtotal", "subtotal",
     r"\bsub ?-?total\b|\bitem(?:s)? total\b|\bcart (?:value|total)\b|\bmrp total\b"),
    ("total", "total", r"\btotal\b|\bpayable\b|\bto pay\b|\bgrand total\b|\bkul\b|कुल"),
)
_COMPILED = tuple((k, c, re.compile(p, re.IGNORECASE)) for k, c, p in RULES)
# Kinds that change what the shopper pays and so belong in the bill ledger.
LEDGER_KINDS: frozenset[str] = frozenset({"item", "subtotal", "delivery", "fee", "tax",
                                          "discount", "addon", "sample", "total"})


@dataclass(frozen=True)
class Label:
    raw: str
    kind: Kind
    canonical: str
    ambiguous: bool = False


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = re.sub(r"\s+", " ", t).strip(" :·-–| ")
    return t


def classify(raw: str) -> Label:
    text = normalise(raw)
    if not text:
        return Label(raw, "unknown", "unlabelled", ambiguous=True)
    for kind, canonical, rx in _COMPILED:
        if rx.search(text):
            return Label(raw, kind, canonical, ambiguous=canonical in ("other_charges", "fee"))
    return Label(raw, "unknown", "unknown", ambiguous=True)


ITEM_QTY_RE = re.compile(r"^(?P<name>.+?)\s*(?:×|\bx|\bqty:?)\s*(?P<qty>\d+)\s*$", re.IGNORECASE)


def item_name_qty(raw: str) -> tuple[str, int] | None:
    m = ITEM_QTY_RE.match(normalise(raw))
    return (m.group("name").strip(), int(m.group("qty"))) if m else None


NEGATED_FEES_RE = re.compile(
    r"\bno (?:other|hidden|extra|additional) (?:fees?|charges?|costs?)\b|\bno fees?\b|"
    r"\bwithout (?:any )?(?:extra|additional|hidden) (?:fees?|charges?)\b", re.IGNORECASE)


def mentions(text: str, canonical: str) -> bool:
    """Does `text` mention the fee type `canonical` (ignoring "no other fees"-style
    negations)? Generic or unlabelled types can't be matched and return False."""
    if canonical in ("unlabelled", "unknown", "fee", "item_quantity"):
        return False
    cleaned = NEGATED_FEES_RE.sub(" ", normalise(text))
    return any(c == canonical and rx.search(cleaned) for _, c, rx in _COMPILED)


def says_no_other_fees(text: str) -> bool:
    return bool(NEGATED_FEES_RE.search(normalise(text)))
