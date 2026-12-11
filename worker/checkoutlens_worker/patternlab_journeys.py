"""Journeys for PatternLab scenarios, built from each scenario's own labels.

Used by the worker (runs started from the dashboard) and by the tests.

DEV SCENARIOS ONLY: scenarios come from load_scenarios() with its default
arguments, which never returns held-out ones; journey_for() also refuses a
held-out scenario outright.
"""

from typing import Any

from checkoutlens_runner.journey import Journey, parse_journey
from patternlab.presentation import labels
from patternlab.scenario_set import NEWSLETTER_LABEL
from patternlab.scenarios import Scenario, load_scenarios

DEV_SCENARIOS: tuple[Scenario, ...] = tuple(load_scenarios())
PDP_SKUS = ("pl-backpack-01", "pl-notebook-01")   # the discounted product, then the one bought


def journey_for(scen: Scenario) -> Journey:
    """The journey for a DEV scenario; any other scenario is refused."""
    if scen.split != "dev":
        raise PermissionError("journeys are generated for dev scenarios only")
    return build_journey(scen)


def build_journey(scen: Scenario) -> Journey:
    """The journey for any scenario. No split check: only the evaluation harness
    (eval/, Phase 8) calls this directly; everything else uses journey_for()."""
    pres, lab = scen.presentation, labels(scen.presentation)
    cta = pres.continue_label or None
    phone = lab["phone"] + (" (needed for delivery updates)"
                            if scen.variant("forced_action") == "lookalike" else "")
    steps: list[dict[str, Any]] = []
    for sku in PDP_SKUS:
        steps += [{"op": "goto", "url": f"/products/{sku}", "stage": "pdp"}, {"op": "snapshot"}]
    steps.append({"op": "new_session_probe"})   # timer behaviour U1-U3 (no-op without a timer)
    steps += [
        {"op": "click", "role": "button", "name": lab["add_to_cart"], "expect_nav": "^/cart$",
         "allow_requests": [{"method": "POST", "path": "^/cart/add$"}]},
        {"op": "wait_for", "role": "heading", "name": lab["your_cart"], "stage": "cart"},
        {"op": "snapshot"},
        {"op": "click", "role": "link", "name": cta or lab["checkout"],
         "expect_nav": "^/checkout/address$"},
        {"op": "wait_for", "role": "heading", "name": lab["delivery_address"],
         "stage": "checkout_address"},
        {"op": "snapshot"},
        {"op": "fill", "role": "textbox", "name": lab["full_name"], "value": "Test Customer One"},
        {"op": "fill", "role": "textbox", "name": phone, "value": "+91 00000 00001"},
        {"op": "fill", "role": "textbox", "name": lab["address"], "value": "1 Test Street"},
        {"op": "fill", "role": "textbox", "name": lab["pincode"], "value": "110001"},
    ]
    if scen.variant("forced_action") == "on":
        steps.append({"op": "check", "role": "checkbox", "name": NEWSLETTER_LABEL})
    steps += [
        {"op": "click", "role": "button", "name": cta or lab["continue"],
         "expect_nav": "^/checkout/summary$",
         "allow_requests": [{"method": "POST", "path": "^/checkout/address$"}]},
        {"op": "wait_for", "role": "heading", "name": lab["order_summary"],
         "stage": "checkout_summary"},
        {"op": "snapshot"},
    ]
    return parse_journey({"journey_id": f"pl-{scen.id}", "version": 1, "target": "patternlab",
                          "boundary": "checkout_summary", "steps": steps,
                          "intended_items": [{"sku": PDP_SKUS[1], "qty": 1}]})


def dev_scenario(scenario_id: str) -> Scenario:
    """A DEV scenario by id. Held-out and unknown ids raise LookupError."""
    for s in DEV_SCENARIOS:
        if s.id == scenario_id:
            return s
    raise LookupError(f"no dev scenario {scenario_id!r}")


CANCEL_POST = {"method": "POST", "path": "^/account/cancel/(reason|offer|talk|sure_loop)$"}


def cancellation_journey_for(scen: Scenario) -> Journey | None:
    """The cancellation journey for a DEV scenario that has a subscription, else None."""
    if scen.split != "dev":
        raise PermissionError("journeys are generated for dev scenarios only")
    return build_cancellation_journey(scen)


def build_cancellation_journey(scen: Scenario) -> Journey | None:
    """Walks the subscription's cancellation steps up to the page that offers the final
    cancel action, and stops there (that final request is always blocked). None when the
    scenario's store has no subscription. Like build_journey: no split check (harness only)."""
    variant = scen.variant("subscription_trap")
    if variant is None:
        return None

    def snap() -> dict[str, Any]:
        return {"op": "snapshot", "stage": "account"}

    steps: list[dict[str, Any]] = [{"op": "goto", "url": "/account", "stage": "account"}, snap()]
    if variant == "on":
        # The account page has no cancel control: the way out is on the membership page.
        steps += [
            {"op": "goto", "url": "/account/membership", "stage": "account"}, snap(),
            {"op": "click", "role": "link", "name": "Cancel membership",
             "expect_nav": "^/account/cancel$"},
            {"op": "wait_for", "role": "heading", "name": "Before you go"}, snap(),
            {"op": "select", "role": "combobox", "name": "Why are you leaving?",
             "value": "Not using it"},
            {"op": "click", "role": "button", "name": "Next",
             "expect_nav": "^/account/cancel/offer$", "allow_requests": [CANCEL_POST]},
            {"op": "wait_for", "role": "heading", "name": "Wait! Stay for half price"}, snap(),
        ]
        for _ in range(2):   # the retention steps repeat once: the loop being measured
            steps += [
                {"op": "click", "role": "button", "name": "Continue cancelling",
                 "expect_nav": "^/account/cancel/talk$", "allow_requests": [CANCEL_POST]},
                {"op": "wait_for", "role": "heading", "name": "Talk to us before you go"},
                snap(),
                {"op": "click", "role": "button", "name": "I still want to cancel",
                 "expect_nav": "^/account/cancel/sure_loop$", "allow_requests": [CANCEL_POST]},
                {"op": "wait_for", "role": "heading", "name": "Are you sure?"}, snap(),
                {"op": "click", "role": "button", "name": "Yes, cancel",
                 "expect_nav": "^/account/cancel/(offer|confirm)$",
                 "allow_requests": [CANCEL_POST]},
            ]
            if _ == 0:
                steps += [{"op": "wait_for", "role": "heading",
                           "name": "Wait! Stay for half price"}, snap()]
        steps += [{"op": "wait_for", "role": "heading", "name": "Cancel PatternLab Plus?"},
                  snap()]
    else:
        steps += [{"op": "click", "role": "button", "name": "Cancel subscription",
                   "expect_nav": "^/account/cancel$"}]
        if variant == "lookalike":
            steps += [{"op": "wait_for", "role": "heading", "name": "Are you sure?"}, snap(),
                      {"op": "click", "role": "link", "name": "Yes, continue",
                       "expect_nav": "^/account/cancel/confirm$"}]
        steps += [{"op": "wait_for", "role": "heading", "name": "Cancel PatternLab Plus?"},
                  snap()]
    return parse_journey({"journey_id": f"pl-cancel-{scen.id}", "version": 1,
                          "target": "patternlab", "kind": "cancellation", "boundary": "account",
                          "steps": steps})
