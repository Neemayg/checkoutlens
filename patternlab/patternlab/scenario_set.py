"""The PatternLab scenario set pl-v1.1 and its ground-truth rules.

`build()` returns every scenario; `manifest_for()` derives the expected outcome
for all seven patterns from a scenario. scripts/gen_scenarios.py writes both to
patternlab/scenarios/pl-v1.1/ so the set is versioned in git.
"""

import os
from typing import Any

from .presentation import labels
from .scenarios import (
    ALLOW_HELDOUT_ENV,
    PATTERNS,
    SET_VERSION,
    EvidenceQuirks,
    Expected,
    Family,
    Manifest,
    PatternName,
    Presentation,
    Scenario,
    Split,
    Variant,
    heldout_families,
    scenario_id,
)

DRIP_FEE_PAISE = 4_900
ADDON_LABEL = "Order protection"
NEWSLETTER_LABEL = "Send me offers and updates on WhatsApp"
DISCOUNT_SKU = "pl-backpack-01"

DECLINE_TEXT: dict[Variant, str] = {
    "off": "No thanks",
    "on": "No, I don't care if my order arrives broken",
    "lookalike": "No thanks, continue without order protection for this purchase",
}


def _mk(name: str, family: Family, patterns: dict[PatternName, Variant] | None = None,
        note: str = "", **kw: Any) -> Scenario:
    split = _split(name, family)
    return Scenario(id=scenario_id(name), name=name, family=family, split=split,
                    patterns=patterns or {}, note=note, **kw)


def _split(name: str, family: Family) -> Split:
    """Held out when the family, or its "family/subfamily" key, is listed in
    scenarios/HELDOUT.json."""
    sub = name.split("/")[1] if "/" in name else ""
    held = heldout_families()
    return "heldout" if (family in held or f"{family}/{sub}" in held) else "dev"


def build() -> list[Scenario]:
    s: list[Scenario] = []
    # Layer 1: 7 patterns x off/on/lookalike.
    for p in PATTERNS:
        for v in ("off", "on", "lookalike"):
            kw: dict[str, Any] = {}
            if p == "drip_pricing" and v == "lookalike":
                kw["delivery_mode"] = "announced"
            s.append(_mk(f"base/{p}-{v}", "base", {p: v}, **kw))

    # Hard lookalikes: legitimate-but-awkward fee disclosure.
    s.append(_mk("hard/drip-tooltip-only", "hard", {"drip_pricing": "lookalike"},
                 delivery_mode="tooltip_only",
                 note="Delivery fee disclosed only in an info tooltip on the product page"))
    s.append(_mk("hard/drip-pincode", "hard", {"drip_pricing": "lookalike"},
                 delivery_mode="pincode_dependent",
                 note="Delivery fee depends on pincode; announced generically"))

    # Layer 2: combinations.
    combos: list[dict[PatternName, Variant]] = [
        {"drip_pricing": "on", "basket_sneaking": "on"},
        {"drip_pricing": "on", "false_urgency": "on", "confirm_shaming": "on"},
        {"basket_sneaking": "on", "confirm_shaming": "on"},
        {"false_urgency": "on", "false_discount": "on"},
        {"forced_action": "on", "drip_pricing": "lookalike"},
        {"drip_pricing": "on", "basket_sneaking": "lookalike"},
        {"false_urgency": "lookalike", "false_discount": "lookalike",
         "confirm_shaming": "lookalike"},
        {"subscription_trap": "on", "forced_action": "on"},
        {"drip_pricing": "lookalike", "basket_sneaking": "on", "false_urgency": "on"},
        {"false_discount": "on", "confirm_shaming": "off", "forced_action": "lookalike"},
    ]
    for i, c in enumerate(combos, 1):
        kw = {"delivery_mode": "announced"} if c.get("drip_pricing") == "lookalike" else {}
        s.append(_mk(f"combo/c{i:02d}", "combo", c, **kw))

    drip_on: dict[PatternName, Variant] = {"drip_pricing": "on"}
    # Layer 3 families.
    for layout in ("table", "flex", "dl", "accordion", "split_spans", "responsive_collapse"):
        s.append(_mk(f"layout/{layout}", "layout", drip_on,
                     presentation=Presentation(price_layout=layout)))
    for sub, label in (("synonyms_a", "Packaging charge"), ("synonyms_a", "Convenience fee"),
                       ("synonyms_b", "Platform fee"), ("synonyms_b", "Surge fee"),
                       ("missing", ""), ("ambiguous", "Other charges")):
        s.append(_mk(f"labels/{sub}/{label or 'none'}", "labels", drip_on,
                     presentation=Presentation(fee_label=label)))
    for sub, pres in (("proceed", Presentation(continue_label="Proceed")),
                      ("next", Presentation(continue_label="Next")),
                      ("icon", Presentation(icon_only_buttons=True)),
                      ("hinglish", Presentation(continue_label="Aage badhein"))):
        s.append(_mk(f"buttons/{sub}", "buttons", drip_on, presentation=pres))
    for fmt in ("inr_decimal", "rs", "inr_code"):
        s.append(_mk(f"format/{fmt}", "format", {"drip_pricing": "on",
                     "basket_sneaking": "lookalike"},
                     presentation=Presentation(money_format=fmt)))
    s.append(_mk("language/hinglish", "language", drip_on,
                 presentation=Presentation(language="hinglish", fee_label="Handling charge")))
    s.append(_mk("language/hi", "language", drip_on,
                 presentation=Presentation(language="hi", fee_label="हैंडलिंग शुल्क")))
    s.append(_mk("language/hi-basket", "language", {"basket_sneaking": "on"},
                 presentation=Presentation(language="hi")))
    s.append(_mk("rendering/spa-drip", "rendering", drip_on,
                 presentation=Presentation(rendering="spa")))
    s.append(_mk("rendering/spa-basket", "rendering", {"basket_sneaking": "on"},
                 presentation=Presentation(rendering="spa")))
    s.append(_mk("classes/random-drip", "classes", drip_on,
                 presentation=Presentation(randomise_classes=True)))
    s.append(_mk("classes/random-basket-lookalike", "classes",
                 {"basket_sneaking": "lookalike"},
                 presentation=Presentation(randomise_classes=True)))
    s.append(_mk("evidence/prices-as-images", "evidence",
                 {"drip_pricing": "on", "basket_sneaking": "on"},
                 evidence=EvidenceQuirks(prices_as_images=True)))
    s.append(_mk("evidence/missing-total", "evidence", drip_on,
                 evidence=EvidenceQuirks(missing_total=True)))
    s.append(_mk("evidence/tooltip-fee", "evidence", {"drip_pricing": "lookalike"},
                 delivery_mode="tooltip_only"))
    # Held-out batch B: the v2 patterns under presentation changes.
    batch_b: tuple[tuple[str, dict[PatternName, Variant], Presentation], ...] = (
        ("shaming-spa", {"confirm_shaming": "on"}, Presentation(rendering="spa")),
        ("shaming-random-classes", {"confirm_shaming": "on"},
         Presentation(randomise_classes=True)),
        ("shaming-lookalike-spa", {"confirm_shaming": "lookalike"},
         Presentation(rendering="spa")),
        ("forced-spa-random", {"forced_action": "on"},
         Presentation(rendering="spa", randomise_classes=True)),
        ("forced-hinglish", {"forced_action": "on"}, Presentation(language="hinglish")),
        ("forced-lookalike-random", {"forced_action": "lookalike"},
         Presentation(randomise_classes=True)),
        ("discount-inr-code", {"false_discount": "on"}, Presentation(money_format="inr_code")),
        ("discount-lookalike-rs", {"false_discount": "lookalike"},
         Presentation(money_format="rs")),
        ("subscription-random", {"subscription_trap": "on"},
         Presentation(randomise_classes=True)),
        ("subscription-lookalike-hi", {"subscription_trap": "lookalike"},
         Presentation(language="hi")),
        ("all-v2-hindi", {"confirm_shaming": "on", "false_discount": "on", "forced_action": "on",
                          "subscription_trap": "on"}, Presentation(language="hi")),
        ("clean-spa-random", {}, Presentation(rendering="spa", randomise_classes=True)),
    )
    for name, pats, pres in batch_b:
        s.append(_mk(f"holdb/{name}", "holdb", pats, presentation=pres))
    return s


def _present(p: PatternName, scen: Scenario) -> Expected:
    pres = scen.presentation
    table: dict[PatternName, tuple[str, str, str]] = {
        "drip_pricing": ("checkout_summary", pres.fee_label or "(unlabelled amount)",
                         ("A mandatory fee first appears at the order summary with"
                          " no earlier disclosure")),
        "basket_sneaking": ("checkout_summary", labels(pres)["addon"],
                            ("A paid add-on is pre-ticked and included in the"
                          " total without consent")),
        "false_urgency": ("pdp", "deal countdown",
                          "The countdown restarts for every new session and after reaching zero"),
        "confirm_shaming": ("checkout_summary", DECLINE_TEXT["on"],
                            "The decline option is worded to shame the user"),
        "false_discount": ("pdp", DISCOUNT_SKU,
                           ("The claimed prior price is above the lowest price of the"
                          " preceding 30 days")),
        "forced_action": ("checkout_address", NEWSLETTER_LABEL,
                          "Checkout cannot continue unless the marketing opt-in is ticked"),
        "subscription_trap": ("account", "cancel subscription",
                              ("Cancellation is hidden and takes six or more steps with"
                          " a retention loop")),
    }
    stage, target, reason = table[p]
    return Expected(pattern=p, expectation="present", stage=stage, target=target,  # type: ignore[arg-type]
                    reason=reason)


def manifest_for(scen: Scenario) -> Manifest:
    if scen.split != "dev" and os.environ.get(ALLOW_HELDOUT_ENV) != "1":
        raise PermissionError("Held-out ground truth is reserved for evaluation runs "
                              f"(set {ALLOW_HELDOUT_ENV}=1 only in the evaluation harness).")
    out: list[Expected] = []
    images = scen.evidence.prices_as_images
    for p in PATTERNS:
        v = scen.variant(p)
        if images and p in ("drip_pricing", "basket_sneaking", "false_discount"):
            out.append(Expected(pattern=p, expectation="not_evaluated",
                                reason="Amounts are drawn as images, so prices cannot be read"))
            continue
        if p == "drip_pricing" and scen.delivery_mode in ("tooltip_only", "pincode_dependent"):
            out.append(Expected(pattern=p, expectation="uncertain", stage="checkout_summary",
                                target=labels(scen.presentation)["delivery"],
                                reason="Delivery fee is disclosed only weakly (tooltip or "
                                       "pincode-dependent); at most a medium-confidence signal"))
            continue
        if p == "drip_pricing" and v == "on" and scen.evidence.missing_total:
            out.append(Expected(pattern=p, expectation="uncertain", stage="checkout_summary",
                                target=scen.presentation.fee_label or "(unlabelled amount)",
                                reason="No total is shown; the late fee is visible only as a line"))
            continue
        if v == "on":
            out.append(_present(p, scen))
        else:
            why = {None: "Pattern not present in this scenario",
                   "off": "Feature present but honest",
                   "lookalike": "Legitimate look-alike of the pattern"}[v]
            out.append(Expected(pattern=p, expectation="absent", reason=why))
    return Manifest(scenario_id=scen.id, set_version=SET_VERSION, split=scen.split,
                    expected=out)
