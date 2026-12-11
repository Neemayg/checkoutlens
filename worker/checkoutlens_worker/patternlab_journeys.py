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
