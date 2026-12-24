"""False discount: a price-integrity check (research A5). Not one of the 13
named patterns of the 2023 Guidelines; linked to Rule 4(13) of the E-Commerce
Amendment Rules 2026 (G.S.R. 789(E)): prior price = the lowest price in the 30
days before a price reduction.

P1 display arithmetic: the claimed percentage does not match the shown prices
   (more than 1 percentage point apart, after rounding). A display
   inconsistency signal on its own, not a false-discount finding.
P2 30-day prior price: the claimed earlier price ("was") is above the lowest
   price charged in the 30 days before the reduction. Checked only when the
   price history passes the sufficiency rule (research A5):
     - one observation for each of the 30 days before the announcement;
     - for the same product, seller and variant;
     - from a permitted source (our own observations; PatternLab's simulated feed
       is accepted for PatternLab targets only, and recorded as a limitation).
   Otherwise P2 is not evaluated: insufficient_historical_price_data.
A shown "was" price with nothing else to check is not an observation.
"""

import datetime as dt
from typing import Any

from checkoutlens_extract.timeline import Timeline

from .findings import Finding, not_evaluated, observed

NAME = "false_discount"
WINDOW_DAYS = 30
PERMITTED_SOURCES = {"own_observation", "simulated"}


def rupees(paise: int) -> str:
    return f"\u20b9{paise / 100:,.0f}"


def sufficient(history: dict[str, Any] | None, target_kind: str) -> tuple[bool, str]:
    """(ok, why) for the history sufficiency rule."""
    if not history:
        return False, "no_history"
    src = history.get("source")
    if src not in PERMITTED_SOURCES or (src == "simulated" and target_kind != "patternlab"):
        return False, "source_not_permitted"
    try:
        announced = dt.date.fromisoformat(str(history["announced_on"]))
        obs = {dt.date.fromisoformat(str(o["date"])): int(o["price_paise"])
               for o in history["observations"]}
    except (KeyError, TypeError, ValueError):
        return False, "malformed_history"
    if not history.get("seller_id") or not history.get("variant_id"):
        return False, "seller_or_variant_unknown"
    days = [announced - dt.timedelta(days=d) for d in range(1, WINDOW_DAYS + 1)]
    missing = [d for d in days if d not in obs]
    if missing:
        return False, f"missing_{len(missing)}_of_{WINDOW_DAYS}_days"
    return True, "ok"


def detect(tl: Timeline, device: str, histories: dict[str, dict[str, Any]] | None = None,
           target_kind: str = "patternlab") -> Finding | None:
    """`histories`: price history per product SKU, from stored observations."""
    images = any(w.endswith(":prices_as_images") for w in tl.warnings)
    claims = []
    for sp in tl.pages:
        if sp.stage != "pdp":
            continue
        prod = sp.page.product
        if prod.get("was_paise") and prod.get("price_paise"):
            claims.append((sp, prod))
    if not claims:
        if images:
            return not_evaluated("false_discount", NAME, device, "prices_as_images",
                                 explanation={"why": "Prices are drawn as images, so no "
                                              "price claim could be read."})
        return None
    for sp, prod in claims:
        was, now, pct = int(prod["was_paise"]), int(prod["price_paise"]), prod.get("claimed_pct")
        sku = str(sp.url).rstrip("/").rsplit("/", 1)[-1]
        signals: list[str] = []
        limitations: list[str] = []
        sig: dict[str, Any] = {"target_ref": sku, "sku": sku, "was_paise": was, "now_paise": now,
                               "claimed_pct": pct}
        if pct is not None and was > 0:
            actual = round((was - now) * 100 / was)
            sig["actual_pct"] = actual
            if abs(actual - int(pct)) > 1:
                signals.append("P1_claimed_percentage_mismatch")
        hist = (histories or {}).get(sku)
        ok, why = sufficient(hist, target_kind)
        sig["history_check"] = why
        if ok and hist is not None:
            low = min(int(o["price_paise"]) for o in hist["observations"]
                      if dt.date.fromisoformat(str(hist["announced_on"]))
                      - dt.timedelta(days=WINDOW_DAYS)
                      <= dt.date.fromisoformat(str(o["date"]))
                      < dt.date.fromisoformat(str(hist["announced_on"])))
            sig["lowest_30_day_paise"] = low
            if was > low:
                signals.append("P2_prior_price_above_30_day_lowest")
            if hist.get("source") == "simulated":
                limitations.append("history_from_simulated_feed")
        if not signals:
            if not ok:
                return not_evaluated(
                    "false_discount", NAME, device, "insufficient_historical_price_data",
                    stage="pdp", signal=sig,
                    explanation={"why": ("A reduced price is shown, but the 30-day price "
                                         f"history is not sufficient ({why}), so the claimed "
                                         "earlier price could not be checked.")})
            continue
        why_parts = []
        if "P1_claimed_percentage_mismatch" in signals:
            why_parts.append(f"display inconsistency: the page claims {pct}% off, but "
                             f"{rupees(was)} to {rupees(now)} is {sig['actual_pct']}% off")
        if "P2_prior_price_above_30_day_lowest" in signals:
            why_parts.append(f"the lowest price in the 30 days before the reduction was "
                             f"{rupees(sig['lowest_30_day_paise'])}, below the claimed "
                             f"earlier price of {rupees(was)}")
        return observed(
            "false_discount", NAME, device,
            confidence=("low" if signals == ["P1_claimed_percentage_mismatch"]
                        else "high" if not limitations else "medium"),
            stage="pdp", signal_ids=signals, limitations=limitations, signal=sig,
            explanation={
                "what": f"The product page shows {rupees(now)}, reduced from {rupees(was)}"
                        + (f" ({pct}% off)." if pct is not None else "."),
                "why": "; ".join(why_parts).capitalize() + ".",
                "expected": ("A claimed percentage is expected to match the prices shown, and "
                             "a shown prior price is expected to be the lowest price of the "
                             "previous 30 days (rule 4(13), Consumer Protection (E-Commerce) "
                             "Rules, 2020, inserted by G.S.R. 789(E), in force from 1 January "
                             "2027). A percentage mismatch alone is a display inconsistency."),
                "cannot_conclude": ("Prices charged outside the observed history, or by other "
                                    "sellers of the same product. The rule says \"thirty days "
                                    "prior to the announcement\"; reading that as the 30 days "
                                    "before it is this tool's interpretation."),
                "exceptions_checked": [f"history_sufficiency: {why}",
                                       "same_seller_and_variant: checked" if ok
                                       else "same_seller_and_variant: not_checked"]},
            evidence=[{"stage": "pdp", "price": "was", "amount_paise": was},
                      {"stage": "pdp", "price": "now", "amount_paise": now}])
    return None
