"""Per-device timeline, ledger and cart diff (Phase 4, task 6).

Built from one device run's snapshot steps, in journey order. It records facts
only (what was shown at which stage); detectors (Phase 5) interpret them.
"""

from dataclasses import dataclass, field
from typing import Any

from .page import Line, PageExtract, extract_page

STAGE_ORDER = ("pdp", "cart", "checkout_address", "checkout_summary")


@dataclass
class StagePage:
    stage: str
    url: str
    page: PageExtract


@dataclass
class LedgerEntry:
    stage: str
    status: str                     # evaluated | not_evaluated | no_bill
    lines: list[Line]               # visible lines
    hidden_lines: list[Line]
    total_paise: int | None


@dataclass
class CartDiff:
    from_stage: str
    to_stage: str
    added: list[tuple[str, int]] = field(default_factory=list)       # (name, qty)
    removed: list[tuple[str, int]] = field(default_factory=list)
    qty_changed: list[tuple[str, int, int]] = field(default_factory=list)


@dataclass
class Timeline:
    pages: list[StagePage]
    ledger: list[LedgerEntry]
    first_seen: dict[str, str]      # line key -> earliest stage where it was shown
    cart_diffs: list[CartDiff]
    total_changes: list[dict[str, Any]]
    disclosures: dict[str, list[str]]
    warnings: list[str]


def line_key(ln: Line) -> str:
    """Identity of a bill line across stages. Item lines are keyed by name only."""
    if ln.kind == "item":
        from .labels import item_name_qty
        nq = item_name_qty(ln.label)
        return "item:" + (nq[0] if nq else ln.label).lower()
    if ln.canonical in ("unlabelled", "unknown", "fee", "other_charges"):
        return f"{ln.canonical}:{ln.label.lower()}"
    return ln.canonical


def build_timeline(steps: list[dict[str, Any]]) -> Timeline:
    """`steps`: snapshot steps of one device run, each {stage, url, snapshot}."""
    pages = [StagePage(str(s["stage"]), str(s.get("url", "")), extract_page(s["snapshot"] or {}))
             for s in steps if s.get("snapshot") is not None and s.get("stage")]
    ledger: list[LedgerEntry] = []
    for sp in pages:
        if sp.page.ledger_status == "no_bill":
            continue
        ledger.append(LedgerEntry(sp.stage, sp.page.ledger_status, sp.page.lines,
                                  sp.page.hidden_lines, sp.page.total_paise))
    first_seen: dict[str, str] = {}
    for entry in ledger:
        for ln in entry.lines + entry.hidden_lines:
            first_seen.setdefault(line_key(ln), entry.stage)
    diffs: list[CartDiff] = []
    changes: list[dict[str, Any]] = []
    evaluated = [e for e in ledger if e.status == "evaluated"]
    for prev, cur in zip(evaluated, evaluated[1:], strict=False):
        pi = {n.lower(): q for n, q, _ in _items(prev)}
        ci = {n.lower(): q for n, q, _ in _items(cur)}
        d = CartDiff(prev.stage, cur.stage)
        d.added = [(n, q) for n, q in ci.items() if n not in pi]
        d.removed = [(n, q) for n, q in pi.items() if n not in ci]
        d.qty_changed = [(n, pi[n], ci[n]) for n in ci if n in pi and pi[n] != ci[n]]
        diffs.append(d)
        if prev.total_paise is not None and cur.total_paise is not None:
            pk = {line_key(ln): ln.paise for ln in prev.lines + prev.hidden_lines}
            ck = {line_key(ln): ln.paise for ln in cur.lines + cur.hidden_lines}
            explained = sum(ck.get(k, 0) - pk.get(k, 0) for k in set(pk) | set(ck))
            delta = cur.total_paise - prev.total_paise
            changes.append({"from": prev.stage, "to": cur.stage, "delta_paise": delta,
                            "explained_by_lines_paise": explained,
                            "unexplained_paise": delta - explained,
                            "new_lines": sorted(set(ck) - set(pk)),
                            "removed_lines": sorted(set(pk) - set(ck))})
    disclosures: dict[str, list[str]] = {}
    for sp in pages:
        disclosures.setdefault(sp.stage, []).extend(sp.page.disclosures)
    warnings = sorted({f"{sp.stage}:{w}" for sp in pages for w in sp.page.warnings})
    # A checkout summary that was captured but showed no bill we could read (frames, canvas, a
    # currency we do not parse...) is "not evaluated", never "nothing found" (DET-11). This holds
    # even when an earlier page had a readable bill: the final amount is what was not seen.
    summaries = [sp for sp in pages if sp.stage == "checkout_summary"]
    if summaries and all(sp.page.ledger_status == "no_bill" for sp in summaries):
        warnings.append("checkout_summary:bill_not_found")
    return Timeline(pages, ledger, first_seen, diffs, changes, disclosures, warnings)


def _items(entry: LedgerEntry) -> list[tuple[str, int, int]]:
    from .labels import item_name_qty
    out = []
    for ln in entry.lines + entry.hidden_lines:
        nq = item_name_qty(ln.label) if ln.kind == "item" else None
        if nq:
            out.append((nq[0], nq[1], ln.paise))
    return out
