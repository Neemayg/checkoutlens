"""A finished audit told as a shopper would want it: what the bill came to, what was added on
the way, whether it adds up, and what each page looked like.

It adds no judgement of its own. A charge is called "added on the way" only when a detector's
finding says so; everything else is what was read from the pages. When the bill could not be
read, it says that instead of showing a number.
"""

from typing import Any

from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_detect.drip import INCLUDED_RE, _disclosure
from checkoutlens_extract.labels import item_name_qty
from checkoutlens_extract.page import Line, PageExtract
from checkoutlens_extract.timeline import STAGE_ORDER, Timeline, build_timeline, line_key

PAGE_NAMES = {"pdp": "Product page", "cart": "Cart", "checkout_address": "Address page",
              "checkout_summary": "Final bill", "account": "Account page"}
IN_PAGE = {"pdp": "on the product page", "cart": "in the cart",
           "checkout_address": "on the address page", "checkout_summary": "on the final bill",
           "account": "on the account page"}
CHECK_NAMES = {
    "drip_pricing": "Fees that show up late", "basket_sneaking": "Extras added for you",
    "false_urgency": "Countdown timers", "confirm_shaming": "Wording that pressures you",
    "false_discount": "Discount claims", "forced_action": "Sign-ups you must accept",
    "subscription_trap": "Cancelling a plan"}
TITLES = {
    "drip_pricing": "A charge showed up late", "basket_sneaking": "Something was added for you",
    "false_urgency": "The countdown isn't a fixed deadline",
    "confirm_shaming": "Saying no is worded to make you feel bad",
    "false_discount": "The discount doesn't match the price history",
    "forced_action": "You're asked to accept something unrelated",
    "subscription_trap": "Cancelling takes far more steps than joining"}
ADVICE = {
    "drip_pricing": "Compare the final total with other shops, not the first price you saw.",
    "basket_sneaking": "Untick or remove it before you pay if you don't want it.",
    "false_urgency": "Take your time. The offer may still be there later.",
    "confirm_shaming": "It's fine to say no. The wording doesn't change what you get.",
    "false_discount": "Judge the price you'd pay now, not the crossed-out one.",
    "forced_action": "If you go ahead, look for a way to unsubscribe afterwards.",
    "subscription_trap": "Check how to cancel before you join."}


def rupees(paise: int) -> str:
    """₹1,24,999 or ₹49.50, in Indian digit grouping."""
    sign, paise = ("-" if paise < 0 else ""), abs(paise)
    whole, part = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    while len(head) > 2:
        tail, head = head[-2:] + "," + tail, head[:-2]
    grouped = f"{head},{tail}" if head else tail
    return f"{sign}₹{grouped}" + (f".{part:02d}" if part else "")


def _first_shown(tl: Timeline, ln: Line, final_stage: str) -> str:
    """The earliest page that showed this line, or stated its exact amount in words."""
    if ln.kind == "item":
        return "pdp"
    seen = tl.first_seen.get(line_key(ln), final_stage)
    if seen not in STAGE_ORDER:
        return final_stage
    for i in range(1, STAGE_ORDER.index(seen) + 1):
        if _disclosure(tl, ln, STAGE_ORDER[i])[0] == "explicit":
            return STAGE_ORDER[i - 1]
    return seen


def _flags(findings: list[dict[str, Any]]) -> dict[tuple[str, int], str]:
    """(line label, paise) -> why a detector picked that bill line out."""
    out: dict[tuple[str, int], str] = {}
    for f in findings:
        sig = f.get("signal") or {}
        for x in sig.get("late_lines", []):
            out[(str(x["label"]), int(x["amount_paise"]))] = (
                "hinted" if x.get("disclosure") == "vague" else "late")
        for label, paise in sig.get("addon_lines", []) if sig.get("pre_ticked") else []:
            out[(str(label), int(paise))] = "already_ticked"
        for x in sig.get("unintended_items", []):
            out[(str(x["item"]), int(x["amount_paise"]))] = "not_chosen"
    return out


NOTES = {"late": "Not shown earlier", "hinted": "Hinted at earlier, without the amount",
         "already_ticked": "Already ticked for you",
         "not_chosen": "You didn't add this"}


def _bill(tl: Timeline, findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    final = next((e for e in reversed(tl.ledger) if e.stage == "checkout_summary"), None)
    if final is None or final.status != "evaluated" or final.total_paise is None:
        return None
    flags = _flags(findings)
    sure = _flags([f for f in findings if f["confidence"] != "low"])
    rows, extra, summed = [], 0, 0
    visible = {id(ln) for ln in final.lines}
    for ln in final.lines + final.hidden_lines:
        if ln.kind == "subtotal":
            continue
        nq = item_name_qty(ln.label) if ln.kind == "item" else None
        flag = flags.get((ln.label or "(no label)", ln.paise)) or (
            flags.get((nq[0], ln.paise)) if nq else None)
        included = bool(INCLUDED_RE.search(ln.label or ""))
        if not included:
            summed += ln.paise
        if flag:
            extra += ln.paise
        shown = _first_shown(tl, ln, final.stage)
        if flag == "not_chosen":
            shown = next((e.stage for e in tl.ledger
                          if any(x.label == ln.label for x in e.lines + e.hidden_lines)), shown)
        rows.append({"label": ln.label or "(no label)", "amount_paise": ln.paise,
                     "amount": "Free" if ln.paise == 0 else rupees(ln.paise),
                     "first_shown": PAGE_NAMES[shown], "note": NOTES.get(flag or ""),
                     "included": included, "folded_away": id(ln) not in visible})
    gap = final.total_paise - summed
    return {"rows": rows, "total_paise": final.total_paise, "total": rupees(final.total_paise),
            "extra_paise": extra, "extra": rupees(extra),
            "extra_unsure": bool(flags) and not sure, "adds_up": gap == 0, "gap": rupees(abs(gap))}


def _bought_page(snaps: list[dict[str, Any]], tl: Timeline) -> int | None:
    """Index of the product page for the thing in the bill (an audit may open others first)."""
    names = {(nq[0] if (nq := item_name_qty(ln.label)) else ln.label).lower()
             for e in tl.ledger for ln in e.lines + e.hidden_lines if ln.kind == "item"}
    pdps = [i for i, s in enumerate(snaps) if s["stage"] == "pdp"]
    hits = [i for i in pdps if str(tl.pages[i].page.product.get("name", "")).lower() in names]
    return hits[-1] if hits else pdps[-1] if pdps else None


def _price_on(stage: str, page: PageExtract) -> str | None:
    paise = page.product.get("price_paise") if stage == "pdp" else page.total_paise
    return rupees(paise) if isinstance(paise, int) else None


def _marks(findings: list[dict[str, Any]]) -> dict[int, list[list[int]]]:
    """Step number -> places on that page's picture a finding points at, in CSS pixels."""
    out: dict[int, list[list[int]]] = {}
    for f in findings:
        for e in f.get("evidence", []):
            p = e["payload"]
            if e["kind"] == "screenshot_crop" and isinstance(p.get("bbox"), dict):
                box = [p["bbox"].get(k) for k in "xywh"]
                marks = out.setdefault(int(p.get("step_idx", -1)), [])
                if all(isinstance(v, int) for v in box) and box not in marks:
                    marks.append([int(v) for v in box])
    return out


def _picture(s: dict[str, Any], images: dict[str, int],
             marks: dict[int, list[list[int]]]) -> dict[str, Any]:
    shot = images.get(str(s["snapshot"].get("screenshot")))
    dom = s["snapshot"].get("dom")
    return {"image": f"/v1/pages/{shot}" if shot is not None else None,
            "marks": marks.get(s["idx"], []),
            "dpr": float((dom.get("dpr") if isinstance(dom, dict) else None) or 1)}


def _pages(steps: list[dict[str, Any]], images: dict[str, int], tl: Timeline,
           snaps: list[dict[str, Any]], marks: dict[int, Any]) -> list[dict[str, Any]]:
    bought, out = _bought_page(snaps, tl), []
    for i, s in enumerate(snaps):
        other = s["stage"] == "pdp" and i != bought
        if other and s["idx"] not in marks:     # a page it only looked at, with nothing on it
            continue
        out.append({"stage": s["stage"], "name": ("Another product page" if other else
                                                  PAGE_NAMES.get(s["stage"], s["stage"])),
                    "price": _price_on(s["stage"], tl.pages[i].page),
                    **_picture(s, images, marks)})
    n = 0
    for s in steps:
        if s["stage"] != "account" or s["op"] != "snapshot" or not s["snapshot"]:
            continue
        n += 1
        out.append({"stage": "account", "name": f"Cancelling, page {n}", "price": None,
                    **_picture(s, images, marks)})
    return out


def _what(f: dict[str, Any]) -> str:
    """One sentence for a shopper, with page text in quotation marks."""
    sig, ex = f.get("signal") or {}, f.get("explanation") or {}
    if f["pattern"] == "drip_pricing" and sig.get("late_lines"):
        parts = [f"“{x['label']}” ({rupees(int(x['amount_paise']))}) first appeared "
                 f"{IN_PAGE.get(x['first_seen_stage'], 'later')}."
                 for x in sig["late_lines"]]
        vague = all(x.get("disclosure") == "vague" for x in sig["late_lines"])
        return " ".join(parts) + (" An earlier page hinted at it without the amount."
                                  if vague else "")
    if f["pattern"] == "basket_sneaking":
        if sig.get("pre_ticked"):
            p = sig["pre_ticked"][0]
            return f"“{p['control']}” was already ticked {IN_PAGE.get(p['stage'], '')}.".replace(
                " .", ".")
        if sig.get("unintended_items"):
            return f"“{sig['unintended_items'][0]['item']}” is in the bill, but nobody added it."
    if f["pattern"] == "false_urgency":
        ids = set(f.get("signal_ids") or [])
        said = []
        if any(s.startswith("U1") for s in ids):
            said.append("the countdown started again when we opened the page as a new visitor")
        if any(s.startswith("U2") for s in ids):
            said.append("it carried on after it should have run out")
        text = " and ".join(said) or "the countdown changed while the offer stayed the same"
        return text[0].upper() + text[1:] + "."
    if f["pattern"] == "subscription_trap" and sig.get("cancellation_steps"):
        n, m = sig["cancellation_steps"], sig.get("signup_steps", 1)
        return (f"It took {n} pages to cancel and {m} to sign up."
                + ("" if sig.get("cancel_on_account_page", True) else
                   " The account page has no cancel option.")
                + (" One page asking you to stay came up twice." if sig.get("repeated_pages")
                   else ""))
    if f["pattern"] == "confirm_shaming" and ex.get("what"):
        return str(ex["what"])
    return " ".join(str(ex[k]) for k in ("what", "why") if ex.get(k))


def _concerns(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One card per kind of finding; the same thing on both screen sizes is one card."""
    cards: dict[str, dict[str, Any]] = {}
    for f in findings:
        p = f["pattern"]
        if f["status"] != "observed":
            continue
        c = cards.setdefault(p, {
            "pattern": p, "title": TITLES[p], "what": _what(f), "advice": ADVICE[p],
            "unsure": f["confidence"] == "low", "devices": [], "finding_ids": []})
        c["unsure"] = c["unsure"] and f["confidence"] == "low"
        c["devices"].append(f["device"])
        c["finding_ids"].append(f["finding_id"])
    return list(cards.values())


def _headline(status: str, bill: dict[str, Any] | None, concerns: list[dict[str, Any]],
              readable: bool) -> tuple[str, str]:
    n = len(concerns)
    if status in ("queued", "running"):
        return "Checking the shop now", ""
    if status == "failed":
        return "We couldn't finish this check", (
            "No result is shown, because the pages were not all seen.")
    if not readable:
        return "The page details of this check have been deleted", (
            "Page text is kept for 30 days. The findings below are still here.")
    if bill is None:
        return "We couldn't read the final bill", (
            "So we can't say what was added. Other checks are below.")
    if bill["extra_paise"] > 0 and bill["extra_unsure"]:
        return (f"{bill['extra']} of your {bill['total']} bill wasn't clear from the start",
                "The marked charges weren't on the first page with their amounts.")
    if bill["extra_paise"] > 0:
        return (f"{bill['extra']} of your {bill['total']} bill was added along the way",
                "The marked charges weren't there when you started.")
    if n:
        return ("The bill is as shown, but " + ("one thing needs" if n == 1 else f"{n} things need")
                + " a look", f"The total is {bill['total']}, with no late charges found.")
    return "Nothing unexpected turned up", (
        f"The total is {bill['total']}, with no late charges found.")


def tell(report: dict[str, Any], steps: list[dict[str, Any]], images: dict[str, int],
         title: str | None, progress: dict[str, Any] | None = None) -> dict[str, Any]:
    """`report`: from report.assemble. `steps`: {device, idx, op, stage, url, snapshot} rows of
    the finished attempt. `images`: screenshot path -> id of a picture that can still be shown."""
    views: dict[str, Any] = {}
    readable = True
    for device, cov in report["coverage"].items():
        if cov["status"] != "succeeded":
            continue
        mine = [s for s in steps if s["device"] == device]
        snaps = [s for s in mine if s["op"] == "snapshot" and s["stage"] != "account"
                 and s["snapshot"]]
        if not snaps:
            readable = False
            continue
        tl = build_timeline(snaps)
        found = [f for f in report["findings"] if f["device"] == device
                 and f["status"] == "observed"]
        views[device] = {"bill": _bill(tl, found), "pages": _pages(mine, images, tl, snaps,
                                         _marks(found))}
    concerns = _concerns(report["findings"])
    main = views.get("desktop_1366") or next(iter(views.values()), None)
    unsure: dict[str, str] = {}
    for f in report["findings"]:
        if f["status"] == "not_evaluated" and f["pattern"] not in {c["pattern"] for c in concerns}:
            unsure.setdefault(f["pattern"], str((f.get("explanation") or {}).get("why")
                                                or "The pages didn't show enough to judge this."))
    head, sub = _headline(report["status"], main["bill"] if main else None, concerns, readable)
    if unsure and not concerns and main and main["bill"]:
        sub += " Some checks couldn't be made; they are listed below."
    done = report["status"] in ("succeeded", "partial") and bool(report["coverage"])
    clear = [CHECK_NAMES[p] for p in report["summary"]["checked_patterns"]
             if p not in unsure and p not in {c["pattern"] for c in concerns}] if done else []
    return {"audit_id": report["audit_id"], "status": report["status"], "title": title,
            "devices": report["devices"],
            "shop": report["target"]["name"], "demo": report["target"]["kind"] == "patternlab",
            "failure_reason": report["failure_reason"],
            "created_at": report["created_at"], "finished_at": report["finished_at"],
            "headline": head, "subline": sub, "concerns": concerns, "views": views,
            "unfinished_devices": [d for d, c in report["coverage"].items()
                                   if c["status"] != "succeeded"],
            "clear": clear,
            "unsure": [{"check": CHECK_NAMES[p], "why": w} for p, w in unsure.items()],
            "blocked_actions": report["guard_events"]["count"],
            "progress": progress, "disclaimer": DISCLAIMER}


def authored(story: dict[str, Any]) -> list[str]:
    """CheckoutLens's own sentences, for the wording check (page text sits in quotes)."""
    out = [story["headline"], story["subline"], *story["clear"]]
    for c in story["concerns"]:
        out += [c["title"], c["what"], c["advice"]]
    for u in story["unsure"]:
        out += [u["check"], u["why"]]
    return out
