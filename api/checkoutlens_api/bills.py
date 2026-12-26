"""Check a bill a person pasted: read the lines, then see what was added and whether it adds up.

`read` turns copied page text into lines the person confirms or corrects. `check` works only from
those confirmed lines. Nothing here opens a page, keeps the pasted text or talks to anything.

What a pasted bill can show: charges added after the first price, and sums that don't match. What
it cannot: whether a countdown was real or a box was ticked beforehand. The result says so.
"""

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Literal

from checkoutlens_extract import labels
from checkoutlens_extract.money import CURRENCY, NUMBER, find_amounts, strip_amounts
from checkoutlens_runner.redact import REDACTED, redact_text

MAX_TEXT = 20_000
MAX_LINES = 60
Kind = Literal["item", "subtotal", "delivery", "fee", "tax", "addon", "discount"]
KINDS: tuple[Kind, ...] = ("item", "subtotal", "delivery", "fee", "tax", "addon", "discount")
CHARGES: tuple[Kind, ...] = ("fee", "addon", "tax", "delivery")

# Amounts that inform but change nothing in the bill.
INFO_RE = re.compile(
    r"\byou(?:'?ll| will| have)?\s+sav|\bsaved\b|\b(?:your|total) savings\b|\bcash ?back\b|"
    r"\bno cost emi\b|\bemi\b|/\s*month|\bper month\b|\binclud(?:es|ing|ed)\b|\bincl\.?\b|"
    r"\binclusive\b|"
    r"\bfree delivery (?:on|above|over|for)\b|\badd\b.{0,40}\bmore\b|\bworth\b|\beligible\b|"
    r"\bmin(?:imum)?\.? (?:order|cart|purchase)\b|\borders? (?:above|over)\b|\bwas\b|"
    r"\bwallet balance\b|\bpoints\b|\bup to\b|\bupto\b", re.IGNORECASE)
MRP_RE = re.compile(r"\bm\.?r\.?p\.?(?=\W|$)|\blist price\b", re.IGNORECASE)
# "Rain surcharge": the shared dictionary has no word for it, and it is never something you chose.
SURCHARGE_RE = re.compile(r"\bsurcharges?\b", re.IGNORECASE)
GOODS_RE = re.compile(r"\btotal mrp\b|\bmrp total\b|\bprice \(\d+ items?\)|\btotal before tax\b|"
                      r"\bbag total\b|\bitems?\s*(?:\(\d+\))?\s*:?\s*$|\bitem total\b",
                      re.IGNORECASE)
UNIT_PRICE_RE = re.compile(rf"\(?\s*{CURRENCY}\s*{NUMBER}\s*(?:/|per)\s*(?:\d*\s*)?"
                           r"(?:g|gm|kg|ml|l|ltr|litre|unit|piece|pc|count|100)\b[^)]*\)?",
                           re.IGNORECASE)
TIMES_RE = re.compile(r"[×x*]", re.IGNORECASE)
BARE_RE = re.compile(r"^(?P<label>.*?[A-Za-z\u0900-\u097f].*?)[\s:]+"
                     r"(?P<n>[-−]?\d[\d,]*(?:\.\d{1,2})?)\s*$")
WORD_RE = re.compile(r"[A-Za-z\u0900-\u097f]{2,}")
NOT_LABEL_RE = re.compile(r"^(?:[\W\d_]+|qty.*|quantity.*|delete|remove|save for later|share|edit|"
                          r"apply|change|in stock|details|view details|see more.*|"
                          r"\d+% off.*|free|\(?\d+ items?\)?)$", re.IGNORECASE)


@dataclass(frozen=True)
class Line:
    label: str
    kind: Kind
    paise: int


def rupees(paise: int) -> str:
    """₹1,04,800 or ₹49.50, grouped the Indian way."""
    whole, cents = divmod(abs(paise), 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    head = re.sub(r"(?<=\d)(?=(?:\d\d)+$)", ",", head)
    text = f"{head},{tail}" if head else tail
    return ("−" if paise < 0 else "") + "₹" + text + (f".{cents:02d}" if cents else "")


# Control characters, marks that reverse the reading order, and halves of a character. None can
# be seen, and the database refuses two of the three. Joiners stay: Indian scripts need them.
HIDDEN_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b\u200e\u200f\u202a-\u202e"
                       r"\u2066-\u2069\ufeff\ud800-\udfff]")


def plain(text: str) -> str:
    return HIDDEN_RE.sub("", text)


def clean(label: str, limit: int = 80) -> str:
    """A label fit to keep: personal details out, white space tidy, bounded."""
    text = redact_text(" ".join(plain(label).split())).replace(REDACTED, "").strip(" ,:;-–|")
    return text[:limit].strip()


def link_host(text: str) -> str | None:
    """The shop's name if all that was pasted is a web address."""
    m = re.fullmatch(r"\s*(?:https?://)?(?:www\.)?((?:[a-z0-9-]{1,63}\.)+[a-z]{2,24})(?:[/?#:]\S*)?\s*",
                     text, re.IGNORECASE)
    return m.group(1).lower() if m else None


# ---------------- reading ----------------

def _split(text: str) -> list[tuple[str | None, list[int]]]:
    """Each useful line as (words or None, amounts in paise). Information lines are left out."""
    money = bool(re.search(CURRENCY, text))
    out: list[tuple[str | None, list[int]]] = []
    for raw in text.splitlines():
        line = UNIT_PRICE_RE.sub(" ", " ".join(raw.replace("\u00a0", " ").split())[:300])
        if not line.strip():
            continue
        found = [a.paise for _, a in find_amounts(line) if a is not None]
        label = strip_amounts(line)
        if not money and not found and (m := BARE_RE.match(line)):
            label, digits = m.group("label"), m.group("n").replace(",", "").replace("−", "-")
            found = [round(float(digits) * 100)]
        words = bool(WORD_RE.search(label)) and not NOT_LABEL_RE.match(label)
        if words and INFO_RE.search(label):
            continue
        if words or found:
            out.append((label if words else None, found))
    return out


def _rows(text: str) -> list[tuple[str, list[int]]]:
    """(label, amounts in paise) for each priced line. A price on a line of its own belongs to the
    words above it, and a struck-out price followed by the real one stay together. A column of
    names followed by a column of prices is paired up in order."""
    parts = _split(text)
    rows: list[tuple[str, list[int]]] = []
    waiting: list[str] = []         # names still without a price
    i = 0
    while i < len(parts):
        label, found = parts[i]
        if label is not None and found:
            rows.append((label, list(found)))
            waiting = []
        elif label is not None:
            waiting.append(label)
        else:
            n = i
            while n < len(parts) and parts[n][0] is None:
                n += 1
            prices = [p for _, p in parts[i:n]]
            names = waiting[-len(prices):]
            if len(prices) > 1 and len(names) == len(prices) and all(
                    labels.classify(x).kind != "unknown" for x in names):
                rows.extend((x, list(p)) for x, p in zip(names, prices, strict=True))
            elif waiting:
                rows.append((waiting[-1], [a for p in prices for a in p]))
            elif rows:
                rows[-1][1].extend(a for p in prices for a in p)
            waiting = []
            i = n
            continue
        i += 1
    return rows


def _pay(label: str, amounts: list[int]) -> int:
    """The amount actually charged on a line that shows more than one."""
    if len(amounts) > 1 and TIMES_RE.search(label) and len(set(amounts)) > 1:
        return amounts[-1]                          # "2 × ₹50  ₹100"
    return min(amounts, key=abs) if len(amounts) > 1 else amounts[0]   # "₹999 ₹499", "₹40 FREE"


def _kind(label: str) -> Kind | Literal["total", "info"]:
    if GOODS_RE.search(label):
        return "subtotal"
    if INFO_RE.search(label) or MRP_RE.search(label) and not re.search("discount", label, re.I):
        return "info"
    kind = labels.classify(label).kind
    if kind == "unknown" and SURCHARGE_RE.search(label):
        return "fee"
    if kind in ("unknown", "sample"):
        return "item"
    return kind  # type: ignore[return-value]


def read(text: str) -> dict[str, Any]:
    """The lines found in a pasted page, for the person to confirm. Not stored."""
    lines: list[Line] = []
    total: int | None = None
    for label, amounts in _rows(plain(text[:MAX_TEXT])):
        kind, paise = _kind(label), _pay(label, amounts)
        if kind == "item" and paise < 0:
            kind = "discount"                       # "Promotion applied  −₹40"
        if kind == "info":
            continue
        if kind == "total":
            total = paise
            continue
        if total is not None and kind == "item":
            continue                                # below the total: suggestions, not the bill
        if kind == "discount":
            paise = -abs(paise)
        name = clean(label)
        if name and (paise or kind != "item") and Line(name, kind, paise) not in lines[-1:]:
            lines.append(Line(name, kind, paise))
    return {"lines": [{"label": x.label, "kind": x.kind, "paise": x.paise}
                      for x in lines[:MAX_LINES]], "total_paise": total}


# ---------------- checking ----------------

def _adds_up(lines: list[Line], total: int) -> tuple[int, bool]:
    """(difference between the total and the lines, tax was already inside the prices)."""
    by = {k: sum(x.paise for x in lines if x.kind == k) for k in KINDS}
    has_subtotal = any(x.kind == "subtotal" for x in lines)
    rest = by["delivery"] + by["fee"] + by["addon"] + by["discount"]
    best: tuple[int, bool] | None = None
    goods = [by["subtotal"], by["item"]] if has_subtotal and by["item"] else \
        [by["subtotal"] if has_subtotal else by["item"]]
    for g in goods:
        for tax_inside in (False, True) if by["tax"] else (False,):
            gap = total - (g + rest + (0 if tax_inside else by["tax"]))
            if best is None or abs(gap) < abs(best[0]):
                best = (gap, tax_inside)
    if best is None:
        raise AssertionError("a bill always has at least one way to be summed")
    return (0, best[1]) if abs(best[0]) < 100 else best      # shops round to the rupee


def adds_up(lines: list[Line], total: int) -> bool:
    return _adds_up(lines, total)[0] == 0


_COST = {"fee": 1, "addon": 1, "tax": 3, "delivery": 4}


def _explain(charges: list[int], kinds: list[Kind], extra: int) -> tuple[list[int], bool]:
    """Which charges make up `extra`: (their positions, whether that is the only way)."""
    pool = sorted(range(len(charges)), key=lambda i: -charges[i])[:12]
    hits = [c for n in range(1, len(pool) + 1) for c in combinations(pool, n)
            if abs(sum(charges[i] for i in c) - extra) < 100]
    if not hits:
        return [], False
    hits.sort(key=lambda c: (sum(_COST[kinds[i]] for i in c), len(c)))
    return sorted(hits[0]), len(hits) == 1


ADVICE = {
    "addon": ("An extra like this can be added without you asking.",
              "If you didn't choose it, go back to the cart and remove it."),
    "fee": ("Shops sometimes add this only on the last page.",
            "Look for a way to remove it, or compare this final total with another shop's."),
    "delivery": ("Delivery is often left out of the first price.",
                 "Check whether a bigger order or slower delivery makes it free."),
    "tax": ("Prices shown to shoppers in India usually have tax inside them.",
            "Compare with a shop whose first price already includes tax."),
}


def check(lines: list[Line], total: int, first: int | None) -> dict[str, Any]:
    """The result shown to the person. `first` is the price they remember seeing at the start."""
    gap, tax_inside = _adds_up(lines, total)
    spots = [i for i, x in enumerate(lines) if x.kind in CHARGES and x.paise > 0
             and not (x.kind == "tax" and tax_inside)]
    values, kinds = [lines[i].paise for i in spots], [lines[i].kind for i in spots]
    extra = total - first if first is not None else None
    marked: list[int] = []
    sure = True
    if extra is not None and extra >= 100:
        got, only = _explain(values, kinds, extra)
        marked, sure = [spots[i] for i in got], only
    elif extra is None:
        marked = [i for i in spots if lines[i].kind in ("fee", "addon")]
    named = sum(lines[i].paise for i in marked)

    if extra is None:
        headline = (f"{rupees(named)} of this bill is extra charges" if named
                    else "No extra charges on this bill")
        subline = ("These may have been shown to you earlier. Add the first price you saw to know "
                   "what was added later." if named
                   else f"You pay {rupees(total)} for what you chose.")
    elif extra >= 100:
        headline = f"{rupees(extra)} was added after you started"
        subline = f"You first saw {rupees(first or 0)}. The bill now says {rupees(total)}."
    elif extra <= -100:
        headline = f"You're paying {rupees(-extra)} less than you first saw"
        subline = f"You first saw {rupees(first or 0)}. The bill now says {rupees(total)}."
    else:
        headline = "Nothing was added"
        subline = f"You first saw {rupees(first or 0)}, and that is what you pay."

    concerns = []
    for i in marked:
        x = lines[i]
        what, advice = ADVICE[x.kind]
        lead = "It wasn't part of the first price you saw. " if extra is not None else ""
        concerns.append({"label": x.label, "amount": rupees(x.paise), "what": lead + what,
                         "advice": advice})
    notes = []
    if extra is not None and extra >= 100 and not marked:
        notes.append(f"No single charge, or set of charges, comes to {rupees(extra)}. An item may "
                     "have been added, or its price may have changed. Check each line.")
    if marked and extra is not None and not sure:
        notes.append("More than one set of charges comes to the same amount, so the marked ones "
                     "are the likeliest, not certain.")
    if gap:
        notes.append(f"The lines come to {rupees(total - gap)}, but the bill asks for "
                     f"{rupees(total)}. That is {rupees(abs(gap))} "
                     f"{'more' if gap > 0 else 'less'}. A line may be missing from what "
                     "you pasted.")
    return {"headline": headline, "subline": subline, "total": rupees(total),
            "total_paise": total, "first": rupees(first) if first is not None else None,
            "first_paise": first, "added_paise": max(extra, 0) if extra is not None else 0,
            "adds_up": gap == 0, "sure": sure and gap == 0, "tax_inside": tax_inside,
            "concerns": concerns, "notes": notes,
            "lines": [{"label": x.label, "kind": x.kind, "amount": rupees(x.paise),
                       "marked": i in marked} for i, x in enumerate(lines)]}


def authored(result: dict[str, Any]) -> list[str]:
    """Every sentence we wrote (not the shop's labels), for the wording check."""
    return [result["headline"], result["subline"], *result["notes"],
                      *(c["what"] + " " + c["advice"] for c in result["concerns"])]
