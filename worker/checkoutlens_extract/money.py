"""Indian price parser: ₹, Rs., INR, lakh or Western grouping, decimals, "/-",
and FREE (including common Hindi words). Amounts are integer paise.

Anything ambiguous (a range, malformed grouping, more than one amount where one
was expected) returns None with a warning instead of a guess.
"""

import re
from dataclasses import dataclass

CURRENCY = r"(?:₹|Rs\.?|INR)"
NUMBER = r"\d(?:[\d,]*\d)?(?:\.\d{1,2})?"
# "FREE" in capitals (and Hindi words) is a price token anywhere; "free"/"Free"
# only as the last word of a text (a bill cell), never inside a sentence.
FREE_RE = r"\bFREE\b|मुफ़्त|मुफ्त|फ्री|\b[Ff]ree\s*$"
# A minus sign counts when it touches the amount ("−₹50") or starts the text ("- ₹50"). A dash
# with spaces on both sides after a word ("Delivery - ₹40") is a separator, not a sign (review
# finding DET-02); discount lines are made negative from their label instead (page.py).
TOKEN_RE = re.compile(
    rf"(?P<neg>(?<!\w\s)[-−–]\s*|[-−–](?=\S))?(?:{CURRENCY}\s*(?P<a>{NUMBER})|(?P<b>{NUMBER})\s*/-)"
    rf"|(?P<free>{FREE_RE})")
LAKH_RE = re.compile(r"^\d{1,2}(,\d{2})*,\d{3}$")      # 1,04,800
WESTERN_RE = re.compile(r"^\d{1,3}(,\d{3})+$")         # 104,800
PLAIN_RE = re.compile(r"^\d+$")
RANGE_RE = re.compile(rf"{CURRENCY}?\s*{NUMBER}\s*(?:-|–|to)\s*{CURRENCY}\s*{NUMBER}")


@dataclass(frozen=True)
class Amount:
    paise: int
    raw: str
    free: bool = False


@dataclass(frozen=True)
class ParseResult:
    amount: Amount | None
    warnings: tuple[str, ...] = ()


def _to_paise(number: str) -> int | None:
    whole, _, frac = number.partition(".")
    if "," in whole and not (LAKH_RE.match(whole) or WESTERN_RE.match(whole)):
        return None
    if not (PLAIN_RE.match(whole.replace(",", ""))):
        return None
    paise = int(whole.replace(",", "")) * 100
    if frac:
        paise += int(frac.ljust(2, "0"))
    return paise


def find_amounts(text: str) -> list[tuple[tuple[int, int], Amount | None]]:
    """Every amount-like token in `text`: (span, Amount or None if malformed)."""
    out: list[tuple[tuple[int, int], Amount | None]] = []
    for m in TOKEN_RE.finditer(text):
        if m.group("free"):
            out.append((m.span(), Amount(0, m.group(0), free=True)))
            continue
        paise = _to_paise(m.group("a") or m.group("b"))
        if paise is not None and m.group("neg"):
            paise = -paise
        out.append((m.span(), Amount(paise, m.group(0).strip()) if paise is not None else None))
    return out


def parse_amount(text: str) -> ParseResult:
    """Exactly one amount in `text`, or None with the reason."""
    if RANGE_RE.search(text):
        return ParseResult(None, ("price_range",))
    found = find_amounts(text)
    if not found:
        return ParseResult(None, ("no_amount",))
    if len(found) > 1:
        return ParseResult(None, ("several_amounts",))
    amount = found[0][1]
    if amount is None:
        return ParseResult(None, ("malformed_amount",))
    return ParseResult(amount)


def strip_amounts(text: str) -> str:
    """`text` without its amount tokens, for use as a label."""
    out = TOKEN_RE.sub(" ", text)
    return re.sub(r"\s+", " ", out).strip(" :·-–|")
