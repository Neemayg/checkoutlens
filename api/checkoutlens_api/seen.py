"""Pages a person read with the Chrome button, one press each: the lines of the last bill, the price
they started from, and what else those pages showed.

The rules are the ones the demo shops are checked with. What differs is what one look can support:
- we did not watch the person shop, so a ticked box may be their own doing, and an item we did not
  see on a product page may be something they chose. Neither is ever called "added for you";
- a countdown is only noted, because telling a real deadline needs a second visit.
The pages themselves are never stored. Only confirmed lines and our own sentences are.
"""

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from checkoutlens_detect import confirm_shaming, forced_action
from checkoutlens_detect.drip import INCLUDED_RE
from checkoutlens_extract.labels import classify, mentions
from checkoutlens_extract.money import find_amounts
from checkoutlens_extract.page import Line, PageExtract, extract_page
from checkoutlens_extract.timeline import StagePage, Timeline

from . import bills

MAX_PAGES = 8
CART_RE = re.compile(r"\b(?:cart|bag|basket)\b|कार्ट", re.IGNORECASE)
# No price is written with this many digits; such rows are not bill lines, and reading them is slow.
ENDLESS_RE = re.compile(r"(?:\d\D{0,2}){40}")
CHARGES = ("fee", "delivery", "tax", "addon")


class Strict(BaseModel):
    """Anything the approved rules don't list (an address, a link, page source) is refused."""
    model_config = {"extra": "forbid"}


class Amount(Strict):
    amount_text: str = Field(max_length=200)
    label: str = Field(max_length=300)
    row_text: str = Field(max_length=400)
    section: str = Field(max_length=200)
    struck: bool
    has_control: bool


class Control(Strict):
    role: Literal["checkbox", "switch", "radio", "button", "link"]
    name: str = Field(max_length=300)
    section: str = Field(max_length=200)
    checked: bool | None
    disabled: bool
    required: bool


class Clock(Strict):
    text: str = Field(max_length=200)
    context: str = Field(max_length=200)


class Picture(Strict):
    label: str = Field(max_length=100)


class Page(Strict):
    heading: str = Field(default="", max_length=200)
    amounts: list[Amount] = Field(default=[], max_length=400)
    controls: list[Control] = Field(default=[], max_length=100)
    timers: list[Clock] = Field(default=[], max_length=20)
    pictures: list[Picture] = Field(default=[], max_length=50)
    texts: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=60)
    unread: bool = False

    def rows(self) -> list[Amount]:
        return [a for a in self.amounts
                if not any(ENDLESS_RE.search(t) for t in (a.amount_text, a.label, a.row_text))]

    def extract(self) -> PageExtract:
        """The same structure the demo-shop checks work from. Only visible things are sent."""
        def shown(rows: list[Any]) -> list[dict[str, Any]]:
            return [{**r.model_dump(), "visible": True} for r in rows]
        return extract_page({"dom": {
            "headings": [{"level": 1, "text": self.heading, "visible": True}],
            "amounts": shown(self.rows()), "controls": shown(self.controls),
            "timers": shown(self.timers), "image_rows": shown(self.pictures),
            "multi_amount_texts": [{"text": t, "visible": True} for t in self.texts],
            "unread_regions": int(self.unread)}})


def _quote(text: str, limit: int = 80) -> str:
    """Page text in our quotation marks: personal details out, and no quotation marks of its own."""
    return "“" + (bills.clean(re.sub(r"[“”\"„‟«»]", "", text), limit) or "(no name)") + "”"


# ---------------- the bill ----------------

def _lines(page: Page, pe: PageExtract) -> tuple[list[bills.Line], int | None]:
    """The bill's lines and total. The strict reader first; the paste reader, which is built for
    untidy pages, when the strict one finds no whole bill."""
    kinds: dict[str, bills.Kind] = {"sample": "item"}
    strict = [bills.Line(bills.clean(ln.label) or "Charge with no name",
                         "fee" if ln.canonical == "unlabelled" else
                         kinds.get(ln.kind, ln.kind),  # type: ignore[arg-type]
                         ln.paise) for ln in pe.lines if not INCLUDED_RE.search(ln.label)]
    if strict and pe.total_paise is not None and bills.adds_up(strict, pe.total_paise):
        return strict[:bills.MAX_LINES], pe.total_paise
    got = bills.read("\n".join(a.row_text for a in page.rows() if not a.struck))
    loose = [bills.Line(x["label"], x["kind"], x["paise"]) for x in got["lines"]]
    total = got["total_paise"]
    if loose and total is not None and (not strict or pe.total_paise is None
                                        or bills.adds_up(loose, total)):
        return loose, total
    return strict[:bills.MAX_LINES], pe.total_paise


def _items(pe: PageExtract) -> dict[str, tuple[int, int]]:
    return {name.lower(): (qty, paise) for name, qty, paise in pe.items}


def _told(page: PageExtract, ln: Line) -> bool:
    """Did this earlier page name the charge with its exact amount?"""
    return any(mentions(t, ln.canonical) and ln.paise in {a.paise for _, a in find_amounts(t) if a}
               for t in page.disclosures)


def _first(before: list[PageExtract], final: PageExtract) -> int | None:
    """What the person had been shown before the final bill, or None when we can't tell."""
    items = _items(final)
    prices = {str(p.product.get("name", "")).lower(): int(p.product["price_paise"])
              for p in before if p.total_paise is None and p.product.get("price_paise")}
    goods = None
    if items and all(n in prices for n in items):
        goods = sum(prices[n] * qty for n, (qty, _) in items.items())
    elif prices and sum(prices.values()) in (
            sum(paise for _, paise in items.values()),
            sum(ln.paise for ln in final.lines if ln.kind == "subtotal")):
        goods = sum(prices.values())
    if goods is not None:
        products = [p for p in before if p.total_paise is None]
        return goods + sum(ln.paise for ln in final.lines
                           if ln.kind in CHARGES and ln.paise > 0
                           and not INCLUDED_RE.search(ln.label)
                           and any(_told(p, ln) for p in products))
    for p in before:
        if p.total_paise is not None:
            return p.total_paise if items and _items(p) == items else None
    return None


# ---------------- what else was there ----------------

def _ticked(pages: list[PageExtract]) -> list[dict[str, str]]:
    last: dict[str, Any] = {}
    for pe in pages:
        for c in pe.controls:
            if c.role in ("checkbox", "switch"):
                last[c.name] = c
    names = [n for n, c in last.items() if c.checked and (
        (c.price_paise or 0) > 0 or (c.price_paise is None and classify(n).kind == "addon"
                                     and not re.search(r"\bfree\b", n, re.IGNORECASE)))]
    return [{"pattern": "basket_sneaking", "title": "A paid extra was ticked",
             "what": f"{_quote(n)} was ticked when you read the page.",
             "advice": "If you didn't tick it yourself, untick it before you pay."}
            for n in names[:5]]


def _noticed(pages: list[PageExtract]) -> list[dict[str, str]]:
    tl = Timeline([StagePage("cart", "", pe) for pe in pages], [], {}, [], [], {}, [])
    out = _ticked(pages)
    if shame := confirm_shaming.detect(tl, "own_browser"):
        out.append({"pattern": "confirm_shaming",
                    "title": "Saying no is worded to make you feel bad",
                    "what": f"The way to say no reads {_quote(shame.signal['decline'])}.",
                    "advice": "It's fine to say no. The wording doesn't change what you get."})
    if forced := forced_action.detect(tl, "own_browser"):
        how = "marked as required" if forced.signal["required"] else \
            "not ticked, and the button to go on was switched off"
        out.append({"pattern": "forced_action",
                    "title": "You're asked to accept something unrelated",
                    "what": f"{_quote(forced.signal['control'])} was {how}.",
                    "advice": "If you go ahead, look for a way to unsubscribe afterwards."})
    return out


def read(pages: list[Page]) -> dict[str, Any]:
    """The bill to confirm, the first price, and what else was noticed. Nothing is stored."""
    seen = [p.extract() for p in pages]
    withs = [i for i, pe in enumerate(seen) if pe.total_paise is not None]
    if not withs:       # no total the strict reader knows; the paste reader may still find one
        withs = [i for i, p in enumerate(pages) if _lines(p, seen[i])[1] is not None]
    notes: list[str] = []
    lines: list[bills.Line] = []
    total = first = None
    if withs:
        at = withs[-1]
        lines, total = _lines(pages[at], seen[at])
        first = _first(seen[:at], seen[at])
        if CART_RE.search(pages[at].heading):
            notes.append("The last bill you read was the cart. Shops can still add charges after "
                         "it, so read the final bill too.")
        if pages[at].pictures and "prices_as_images" in seen[at].warnings:
            notes.append("Some prices on that page are pictures, which we can't read. Check the "
                         "lines against the page.")
    else:
        notes.append("None of the pages you read shows a bill with a total. Open the cart or the "
                     "final bill and press the button there.")
    clock = next((t for pe in seen for t in pe.timers if t.remaining_s is not None), None)
    if clock:
        notes.append(f"A countdown was showing ({_quote(clock.context or clock.text)}). One look "
                     "can't tell whether it is a real deadline.")
    return {"lines": [{"label": x.label, "kind": x.kind, "paise": x.paise} for x in lines],
            "total_paise": total, "first_paise": first, "noticed": _noticed(seen), "notes": notes}


def authored(got: dict[str, Any]) -> list[str]:
    """Every sentence we wrote, for the wording check. Page text sits in quotation marks."""
    return [*got["notes"], *(s for n in got["noticed"]
                             for s in (n["title"], n["what"], n["advice"]))]
