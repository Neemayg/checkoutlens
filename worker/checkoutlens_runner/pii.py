"""Names and postal addresses in page text (review DET-12). Used by redact.py and capture.py.

Three sources, most certain first:
1. what this run typed into name, address, phone, email or PIN fields: removed wherever the page
   repeats it;
2. text after a label ("Deliver to: ...", "Full name: ...");
3. text with the shape of an Indian postal address, and names inside an address block.

What is left alone on purpose: anything next to a price, and capitalised words on their own, which
on a shop page are usually products or brands. So a person's name that stands alone, that the run
did not type and that no label or address block marks, is NOT recognised.
"""

import re

PERSONAL_FIELD_RE = re.compile(
    r"\b(?:name|phone|mobile|e-?mail|address|street|house|flat|landmark|area|locality|city|town|"
    r"pin\s*-?code|pincode|postal|postcode|zip)\b|नाम|पता|फ़ोन|फोन|मोबाइल|पिन", re.IGNORECASE)
NOT_PERSONAL_FIELD_RE = re.compile(r"\b(?:gift|coupon|product|search|company)\b", re.IGNORECASE)

_MONEY_BEFORE = r"(?<![₹\d.,])(?<!₹ )(?<!Rs )(?<!Rs\. )(?<!INR )"


def _case(words: str) -> str:
    """Lower, Title and UPPER forms, for patterns where other letters must stay case-sensitive."""
    out = []
    for w in words.split():
        out += [w, w.capitalize(), w.upper()]
    return "|".join(dict.fromkeys(out))


# Bounded and anchored at a word start: a page can hold one endless word (tested for time).
_CAP = r"(?<![A-Za-z])[A-Z][A-Za-z'’.]{0,30}"
_PIN = _MONEY_BEFORE + r"[1-9]\d{2} ?\d{3}(?![\d,.]\d|\d)"
_STREET = _case("road rd street nagar marg colony lane vihar layout enclave apartment apartments "
                "society chowk gali puram bagh mohalla residency avenue")
_PREMISES = _case("flat house plot door shop block tower room unit apt")
_NOT_NAME = (r"(?!(?:Deliver|Delivery|Delivering|Ship|Shipping|Address|Billing|Order|Total|Free|"
             r"Pay|Item|Items|Change|Edit|Add|Home|Work|Office|Name|Phone|Your|My|The|Buy|Get|Sale)"
             r"\b)")
# "Asha Verma, 12 MG Road, Indiranagar, Bengaluru - 560038". The street word has to end its
# phrase, so "2 Hot Wheels Street Racer" is not an address.
ADDRESS = (
    r"(?:" + _NOT_NAME + _CAP + r"(?: " + _CAP + r"){0,3}\s*[,:–-]\s*)?"
    r"(?:(?:" + _PREMISES + r")\.?(?: ?[Nn]o\.?)? ?[\w/-]{1,8},?\s+)?"
    r"(?:#\s?)?" + _MONEY_BEFORE + r"\b\d{1,5}[A-Za-z]?(?:[/-]\w{1,5}){0,3},?\s+"
    r"(?:(?:" + _CAP + r"|\d{1,3}(?:st|nd|rd|th)),?\s+){1,5}?(?:" + _STREET + r")\b\.?"
    r"(?=\s*(?:$|[,;|\n(–-]|\d))"
    r"(?:\s*[,–-]\s*" + _NOT_NAME + _CAP + r"(?: " + _CAP + r"){0,3}"
    r"(?=\s*(?:$|[,;|.\n–-]|\d))){0,6}"
    r"(?:\s*[,–-]?\s*" + _PIN + r")?")
# Any comma-separated run of short parts that ends in "City 560038" or "State - 560038".
ADDRESS_BY_PIN = (
    r"(?<![^\s|;:(])(?:[^\s,₹|\n][^,₹|\n]{1,39},\s*){1,6}[^,₹|\n]{0,25}?\b" + _CAP +
    r"\s*[,–-]?\s*" + _PIN + r"(?=\s*(?:$|[,.;|)\n]|India\b))")
ADDRESS_RE = re.compile(ADDRESS + "|" + ADDRESS_BY_PIN)

LABELLED_PIN_RE = re.compile(r"((?:\bpin\s*-?\s*code|\bpostal\s+code|\bpin|पिन\s*कोड)\s*[:\-–]?\s*)"
                             + _PIN, re.IGNORECASE)
_STOP = (r"(?=\s*(?:₹|\bRs\b|\bINR\b|\bFREE\b|[|\n]|$|\b(?:delivery|shipping|subtotal|total|change|"
         r"edit|handling|fees?|charges?|items?|qty|quantity|phone|mobile|e-?mail|pay|payment|"
         r"by\s+\w+day|in\s+\d)\b))")
LABELLED_RE = re.compile(
    r"\b((?:deliver(?:ing|y|ed)?|ship(?:ping|ped)?|bill(?:ing|ed)?)\s+to|"
    r"(?:full|customer|recipient|receiver|contact|first|last)(?:'s)?\s+name|recipient|"
    r"(?:delivery|shipping|billing|home|work|office|postal)\s+address|address)(\s*[:–-]\s*)"
    r"(?!\s*(?:free|standard|express|\d+\s*(?:-\s*\d+\s*)?(?:days?|hours?|hrs?)|₹|Rs|\[))"
    r"([^₹|\n]{2,160}?)" + _STOP, re.IGNORECASE)
# "Deliver to Asha Verma" without a colon: capitalised words only.
DELIVER_TO_RE = re.compile(
    r"\b((?:[Dd]eliver(?:ing)?|[Ss]hip(?:ping)?) to )"
    r"(?!(?:Home|Work|Office|India|This|Your|My|All|Store|Door|Pin|PIN|Pincode|New|Multiple|A)\b)"
    r"(" + _CAP + r"(?: " + _CAP + r"){0,3})")

BLOCK_HEADING_RE = re.compile(
    r"(?:deliver(?:y|ing)?|shipping|billing|saved|your|selected)\s+address|deliver(?:ing)?\s+to|"
    r"ship(?:ping)?\s+to|recipient|contact\s+(?:details|information)|डिलीवरी\s+(?:का\s+)?पता",
    re.IGNORECASE)
_LONE_NAME_RE = re.compile(_NOT_NAME + _CAP + r"(?: " + _CAP + r"){1,3}")
_ARIA_HEADING_RE = re.compile(r'^\s*- heading "([^"]*)"')
_ARIA_TEXT_RE = re.compile(r"^(\s*- (?:paragraph|text|listitem|strong|emphasis|generic|definition|"
                           r"term|cell)(?: \[[^\]]*\])*: )(.*)$")


def is_personal_field(label: str) -> bool:
    return bool(PERSONAL_FIELD_RE.search(label)) and not NOT_PERSONAL_FIELD_RE.search(label)


def known_patterns(values: list[str]) -> list[re.Pattern[str]]:
    """One pattern per typed value: any case, any white space, never an amount of money."""
    out = []
    for v in sorted({" ".join(v.split()) for v in values}, key=len, reverse=True):
        if len(v) < 3:
            continue
        body = r"\s+".join(re.escape(w) for w in v.split(" "))
        out.append(re.compile(_MONEY_BEFORE + r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE))
    return out


def redact_names_and_addresses(text: str, mark: str, known: list[re.Pattern[str]]) -> str:
    for rx in known:
        text = rx.sub(mark, text)
    text = ADDRESS_RE.sub(mark, text)
    text = LABELLED_RE.sub(lambda m: m.group(1) + m.group(2) + mark, text)
    text = DELIVER_TO_RE.sub(lambda m: m.group(1) + mark, text)
    return LABELLED_PIN_RE.sub(lambda m: m.group(1) + mark, text)


def redact_block_name(text: str, mark: str) -> str:
    """A text that is nothing but a capitalised name. Call only for text in an address block."""
    return mark if _LONE_NAME_RE.fullmatch(text.strip()) else text


def redact_aria_blocks(aria: str, mark: str) -> str:
    """Names standing alone between an address heading and the next heading."""
    out, inside = [], False
    for line in aria.split("\n"):
        h = _ARIA_HEADING_RE.match(line)
        if h:
            inside = bool(BLOCK_HEADING_RE.search(h.group(1)))
        t = _ARIA_TEXT_RE.match(line)
        if inside and t:
            line = t.group(1) + redact_block_name(t.group(2), mark)
        out.append(line)
    return "\n".join(out)
