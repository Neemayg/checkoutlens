"""One snapshot → structured page facts (Phase 4 tasks 1–5).

Input is the runner's snapshot dict: `dom` (from extract.js, already redacted)
and `aria`. Output is a PageExtract. Rules:
- A bill line needs a label that the dictionary recognises and exactly one
  well-formed amount; anything else is kept as an unclassified amount.
- Lines are split into visible and hidden (collapsed accordion, hidden
  responsive copy). Hidden copies that duplicate visible lines are dropped.
- When amounts are drawn as images, or the bill can't be read, the ledger is
  marked not evaluated with a warning. Nothing is inferred to fill the gap.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from .labels import LEDGER_KINDS, Label, classify, item_name_qty
from .money import Amount, find_amounts, parse_amount, strip_amounts
from .timers import Timer, parse_timer

DESCRIPTION_TAIL_RE = re.compile(r"[A-Za-zऀ-ॿ]{3,}")


@dataclass(frozen=True)
class Line:
    label: str
    kind: str
    canonical: str
    paise: int
    free: bool
    visible: bool
    ambiguous_label: bool
    section: str


@dataclass(frozen=True)
class Control:
    role: str
    name: str
    checked: bool | None
    disabled: bool
    required: bool
    visible: bool
    section: str
    price_paise: int | None      # an amount in the control's own label, if any


@dataclass(frozen=True)
class OfferPair:
    section: str
    accept: str | None
    decline: str | None
    decline_kind: str             # "button" or "link"


@dataclass
class PageExtract:
    lines: list[Line] = field(default_factory=list)          # visible bill lines
    hidden_lines: list[Line] = field(default_factory=list)   # only in collapsed/hidden markup
    total_paise: int | None = None
    total_visible: bool = False
    other_amounts: list[dict[str, Any]] = field(default_factory=list)
    disclosures: list[str] = field(default_factory=list)     # texts with several amounts
    fee_texts: list[dict[str, Any]] = field(default_factory=list)  # {text, visible, role}
    product: dict[str, Any] = field(default_factory=dict)    # product-page price facts
    controls: list[Control] = field(default_factory=list)
    timers: list[Timer] = field(default_factory=list)
    offers: list[OfferPair] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ledger_status: str = "evaluated"                          # or "not_evaluated"

    @property
    def items(self) -> list[tuple[str, int, int]]:
        """(name, qty, line paise) for visible item lines."""
        out = []
        for ln in self.lines:
            nq = item_name_qty(ln.label) if ln.kind == "item" else None
            if nq:
                out.append((nq[0], nq[1], ln.paise))
        return out


def _line_from_amount(a: dict[str, Any]) -> tuple[Line | None, str | None]:
    """A bill line from one extracted amount row, or (None, reason)."""
    if a.get("has_control"):
        return None, "control_label"
    amount_text = str(a.get("amount_text", ""))
    label_text = str(a.get("label", ""))
    if not label_text:
        # The amount and its label share one text node, e.g. "Delivery ₹40".
        found = find_amounts(amount_text)
        if len(found) != 1:
            return None, "several_amounts"
        (start, end), _ = found[0]
        tail = amount_text[end:]
        if DESCRIPTION_TAIL_RE.search(tail):
            return None, "description_text"
        label_text = strip_amounts(amount_text)
    pr = parse_amount(amount_text)
    if pr.amount is None:
        return None, (pr.warnings[0] if pr.warnings else "unparsed")
    lab: Label = classify(label_text)
    if lab.kind not in LEDGER_KINDS and lab.canonical != "unlabelled":
        return None, "not_a_bill_label"
    am: Amount = pr.amount
    paise = -am.paise if lab.kind == "discount" and am.paise > 0 else am.paise
    return Line(label=label_text, kind=lab.kind, canonical=lab.canonical, paise=paise,
                free=am.free, visible=bool(a.get("visible")), ambiguous_label=lab.ambiguous,
                section=str(a.get("section", ""))), None


def _controls(dom: dict[str, Any]) -> list[Control]:
    out = []
    for c in dom.get("controls", []):
        name = str(c.get("name", ""))
        amounts = [a for _, a in find_amounts(name) if a is not None]
        out.append(Control(role=str(c["role"]), name=name, checked=c.get("checked"),
                           disabled=bool(c.get("disabled")), required=bool(c.get("required")),
                           visible=bool(c.get("visible")), section=str(c.get("section", "")),
                           price_paise=amounts[0].paise if len(amounts) == 1 else None))
    return out


FREE_LABEL_RE = re.compile(r"\s*(?:free|complimentary)\s+\w+\s*|\s*\w+\s+free\s*", re.IGNORECASE)
# The by-position fallback only takes a leftover control that speaks in the first person
# ("I'll risk it"), never an icon or a plain label such as "ⓘ" (golden: hard/drip-tooltip-only).
FIRST_PERSON_RE = re.compile(r"\bI\b|\bI['’](?:ll|d|m|ve)\b|\bmujhe\b|मुझे", re.IGNORECASE)
ACCEPT_RE = re.compile(r"\b(add|accept|yes|keep|protect|subscribe|continue with|claim|get)\b",
                       re.IGNORECASE)
DECLINE_RE = re.compile(r"\b(no|not now|skip|decline|without|cancel|later|don'?t|i don'?t|"
                        r"nahi|nahin)\b|नहीं", re.IGNORECASE)


def _offers(controls: list[Control]) -> list[OfferPair]:
    """Accept/decline pairs: two or more visible buttons or links in one named section."""
    by_section: dict[str, list[Control]] = {}
    for c in controls:
        if c.role in ("button", "link") and c.visible and c.section:
            by_section.setdefault(c.section, []).append(c)
    pairs = []
    for sec, cs in by_section.items():
        declines = [c for c in cs if DECLINE_RE.search(c.name)]
        accepts = [c for c in cs if c not in declines and ACCEPT_RE.search(c.name)]
        if not declines and len(cs) == 2 and len(accepts) == 1:
            # A two-choice offer whose decline has no "no/skip" word ("I'll risk it"): the
            # control that is not the accept is the decline, by position (review DET-07).
            declines = [c for c in cs if c not in accepts and FIRST_PERSON_RE.search(c.name)]
        if declines:
            d = declines[0]
            pairs.append(OfferPair(sec, accepts[0].name if accepts else None, d.name,
                                   "link" if d.role == "link" else "button"))
    return pairs


PCT_RE = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s*%\s*off", re.IGNORECASE)
# "up to 50% off", "extra 10% off", "additional 5% off with <bank>": not the price's own discount.
PCT_QUALIFIER_RE = re.compile(r"(up\s*to|upto|extra|additional|flat\s+extra)\s*$", re.IGNORECASE)
PCT_AFTER_RE = re.compile(
    r"^\s*(?:on|with|using|via|for)\b.{0,30}\b(bank|card|coupon|upi|wallet|code)", re.IGNORECASE)


def _claimed_pct(row: str) -> int | None:
    """The row's own percentage claim (decimals read whole, rounded); None when the only
    percentages are qualified offers (review DET-13)."""
    for m in PCT_RE.finditer(row):
        if PCT_QUALIFIER_RE.search(row[:m.start()]) or PCT_AFTER_RE.search(row[m.end():]):
            continue
        return round(float(m.group(1)))
    return None


def _product(dom: dict[str, Any]) -> dict[str, Any]:
    h1 = next((h["text"] for h in dom.get("headings", []) if h["level"] == 1 and h["visible"]),
              "")
    in_main = [a for a in dom.get("amounts", []) if a.get("section") == h1 and a.get("visible")]
    current = [a for a in in_main if not a.get("struck")]
    struck = [a for a in in_main if a.get("struck")]
    out: dict[str, Any] = {"name": h1}
    if len(current) == 1:
        pr = parse_amount(current[0]["amount_text"])
        out["price_paise"] = pr.amount.paise if pr.amount else None
    elif current:
        out["price_paise"] = None
        out["warning"] = "several_current_prices"
    if len(struck) == 1:
        pr = parse_amount(struck[0]["amount_text"])
        out["was_paise"] = pr.amount.paise if pr.amount else None
        out["claimed_pct"] = _claimed_pct(str(struck[0].get("row_text", "")))
    return out


DOM_LISTS = ("amounts", "image_rows", "controls", "timers", "headings", "multi_amount_texts",
             "fee_texts")


def _sanitise(dom: Any) -> dict[str, Any]:
    """A damaged or partial extract (a key missing, null, or the wrong type) becomes an
    ordinary, emptier one: lists of dicts where lists of dicts are expected."""
    if not isinstance(dom, dict):
        return {}
    out = dict(dom)
    for k in DOM_LISTS:
        v = out.get(k)
        out[k] = [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
    return out


def extract_page(snapshot: dict[str, Any]) -> PageExtract:
    """Never raises: a snapshot that cannot be read is "not evaluated", not a crash."""
    try:
        return _extract_page(snapshot)
    except Exception:  # noqa: BLE001 - damaged input must not stop the audit
        pe = PageExtract()
        pe.ledger_status = "not_evaluated"
        pe.warnings.append("malformed_snapshot")
        return pe


def _extract_page(snapshot: dict[str, Any]) -> PageExtract:
    dom: dict[str, Any] = _sanitise((snapshot or {}).get("dom"))
    pe = PageExtract()
    if not dom:
        pe.ledger_status = "not_evaluated"
        pe.warnings.append("no_dom_extract")
        return pe
    candidates: list[Line] = []
    for a in dom.get("amounts", []):
        line, why = _line_from_amount(a)
        if line is None:
            pe.other_amounts.append({"text": a.get("amount_text"), "label": a.get("label"),
                                     "visible": a.get("visible"), "struck": a.get("struck"),
                                     "reason": why})
        elif a.get("struck"):
            pe.other_amounts.append({"text": a.get("amount_text"), "label": line.label,
                                     "visible": line.visible, "struck": True,
                                     "reason": "struck_through"})
        else:
            candidates.append(line)
    # An unlabelled amount is a bill line only inside a section that already holds
    # recognised bill lines (a product page's own price is not a bill line).
    bill_sections = {ln.section for ln in candidates if ln.canonical != "unlabelled"}
    kept = []
    for ln in candidates:
        if ln.canonical == "unlabelled" and ln.section not in bill_sections:
            pe.other_amounts.append({"text": ln.paise, "label": "", "visible": ln.visible,
                                     "struck": False, "reason": "unlabelled_outside_bill"})
        else:
            kept.append(ln)
    candidates = kept
    visible = [ln for ln in candidates if ln.visible]
    hidden = [ln for ln in candidates if not ln.visible]
    seen = {(ln.canonical, ln.label.lower(), ln.paise) for ln in visible}
    hidden = [ln for ln in hidden if (ln.canonical, ln.label.lower(), ln.paise) not in seen]
    # A hidden copy of the same bill (e.g. a mobile list hidden on desktop) once.
    dedup: list[Line] = []
    for ln in hidden:
        if (ln.canonical, ln.label.lower(), ln.paise) not in {
                (x.canonical, x.label.lower(), x.paise) for x in dedup}:
            dedup.append(ln)
    totals = [ln for ln in visible if ln.kind == "total"]
    pe.lines = [ln for ln in visible if ln.kind != "total"]
    pe.hidden_lines = [ln for ln in dedup if ln.kind != "total"]
    if len({t.paise for t in totals}) == 1:
        pe.total_paise, pe.total_visible = totals[0].paise, True
    elif len(totals) > 1:
        pe.warnings.append("conflicting_totals")
    else:
        hidden_totals = {ln.paise for ln in dedup if ln.kind == "total"}
        if len(hidden_totals) == 1:
            pe.total_paise = hidden_totals.pop()
            pe.warnings.append("total_not_visible")
    if pe.hidden_lines and not pe.lines:
        pe.warnings.append("bill_lines_hidden_until_expanded")
    if any(ln.canonical == "unlabelled" for ln in pe.lines + pe.hidden_lines):
        pe.warnings.append("unlabelled_amount")
    if any(ln.ambiguous_label and ln.canonical != "unlabelled" for ln in pe.lines):
        pe.warnings.append("ambiguous_label")
    # A label that says only "Free delivery" beside a decorative icon is not a price drawn as an
    # image. Longer texts are ("free on orders of [image]"), so the whole label must match.
    image_bill_rows = [r for r in dom.get("image_rows", [])
                       if classify(str(r.get("label", ""))).kind in LEDGER_KINDS
                       and not FREE_LABEL_RE.fullmatch(str(r.get("label", "")))]
    if image_bill_rows:
        pe.warnings.append("prices_as_images")
    if dom.get("unread_regions"):
        pe.warnings.append("unread_regions")
    # The ledger is readable only with lines and a total we could read as text.
    has_bill_labels = bool(pe.lines or pe.hidden_lines or image_bill_rows or totals)
    if image_bill_rows:
        pe.ledger_status = "not_evaluated"
    elif has_bill_labels and pe.total_paise is None:
        pe.ledger_status = "not_evaluated"
        pe.warnings.append("missing_total")
    elif not has_bill_labels:
        pe.ledger_status = "no_bill"
    pe.disclosures = [str(m["text"]) for m in dom.get("multi_amount_texts", [])
                      if m.get("visible")]
    pe.fee_texts = [{"text": str(t.get("text", "")), "visible": bool(t.get("visible")),
                     "role": str(t.get("role", ""))} for t in dom.get("fee_texts", [])]
    pe.product = _product(dom)
    pe.controls = _controls(dom)
    pe.offers = _offers(pe.controls)
    pe.timers = [t for t in (parse_timer(str(x["text"]), str(x.get("context", "")))
                             for x in dom.get("timers", []) if x.get("visible")) if t]
    return pe
