"""Phase 9 unit tests: confirm shaming, forced action and false discount on small,
synthetic page extracts (no browser). Each test isolates one rule."""

import datetime as dt
from typing import Any

from checkoutlens_detect import confirm_shaming, false_discount, forced_action
from checkoutlens_detect.findings import wording_problems
from checkoutlens_extract.timeline import Timeline, build_timeline


def ctl(name: str, role: str = "button", section: str = "", **kw: Any) -> dict[str, Any]:
    return {"role": role, "name": name, "section": section, "visible": True,
            "checked": None, "disabled": False, "required": False, **kw}


def page(stage: str, controls: list[dict[str, Any]] | None = None,
         amounts: list[dict[str, Any]] | None = None,
         headings: list[dict[str, Any]] | None = None, url: str | None = None) -> dict[str, Any]:
    return {"stage": stage, "url": url or f"http://shop.test/{stage}", "snapshot": {"dom": {
        "amounts": amounts or [], "image_rows": [], "controls": controls or [], "timers": [],
        "headings": headings or [], "multi_amount_texts": [], "fee_texts": []}}}


def tl(*pages: dict[str, Any]) -> Timeline:
    return build_timeline(list(pages))


# ---------------- confirm shaming ----------------

def offer(decline: str, accept: str = "Add protection",
          role: str = "button") -> list[dict[str, Any]]:
    sec = "Protection plan"
    return [ctl(accept, section=sec), ctl(decline, role=role, section=sec)]


def test_shaming_first_person_decline_is_observed_medium() -> None:
    f = confirm_shaming.detect(
        tl(page("cart", offer("No thanks, I don't care about protecting my purchase"))), "d")
    assert f and f.status == "observed" and f.confidence == "medium"
    assert "CS1_decline_worded_to_shame" in f.signal_ids
    assert "wording_judgement" in f.limitations
    assert wording_problems(f) == []


def test_shaming_neutral_decline_is_not_flagged() -> None:
    for neutral in ("No thanks", "Skip", "Not now", "Continue without protection"):
        assert confirm_shaming.detect(tl(page("cart", offer(neutral))), "d") is None, neutral


def test_shaming_link_decline_adds_prominence_signal() -> None:
    f = confirm_shaming.detect(
        tl(page("cart", offer("No, I don't want to save money", role="link"))), "d")
    assert f and "CS3_decline_less_prominent" in f.signal_ids


def test_shaming_hinglish_wording_is_recognised() -> None:
    f = confirm_shaming.detect(tl(page("cart", offer("Nahi, mujhe bachat nahi chahiye"))), "d")
    assert f and f.status == "observed"


def test_shaming_needs_a_decline_control() -> None:
    assert confirm_shaming.detect(tl(page("cart", [ctl("Add protection", section="Plan")])),
                                  "d") is None


# ---------------- forced action ----------------

def optin(name: str = "Send me offers and promotions on WhatsApp", **kw: Any) -> dict[str, Any]:
    return ctl(name, role="checkbox", **{"checked": False, **kw})


def test_forced_required_marketing_optin_is_medium() -> None:
    f = forced_action.detect(tl(page("checkout_address", [optin(required=True)])), "d")
    assert f and f.confidence == "medium" and f.signal_ids == ["F1_marketing_optin_required"]
    assert wording_problems(f) == []


def test_forced_disabled_continue_is_low_alone_and_both_is_high() -> None:
    # Review DET-06: a disabled button beside an unticked box is only an observation (the
    # runner never ticks the box to see whether it enables the button), so it is low alone.
    gate = ctl("Continue to payment", disabled=True)
    only_gate = forced_action.detect(tl(page("checkout_address", [optin(), gate])), "d")
    assert only_gate and only_gate.confidence == "low"
    assert only_gate.signal_ids == ["F2_continue_disabled_until_ticked"]
    both = forced_action.detect(tl(page("checkout_address", [optin(required=True), gate])), "d")
    assert both and both.confidence == "high" and len(both.signal_ids) == 2


def test_forced_optional_optin_and_enabled_continue_is_fine() -> None:
    assert forced_action.detect(
        tl(page("checkout_address", [optin(), ctl("Continue to payment")])), "d") is None


def test_forced_purchase_terms_consent_is_not_a_marketing_optin() -> None:
    terms = ctl("I agree to the terms and conditions and return policy", role="checkbox",
                checked=False, required=True)
    assert forced_action.detect(tl(page("checkout_summary", [terms])), "d") is None


def test_forced_ignores_pages_outside_checkout() -> None:
    assert forced_action.detect(tl(page("pdp", [optin(required=True)])), "d") is None


def test_forced_a_ticked_box_with_enabled_button_is_not_gated() -> None:
    box = optin(checked=True)
    assert forced_action.detect(tl(page("checkout_address", [box, ctl("Continue")])), "d") is None


# ---------------- false discount ----------------

TODAY = dt.date(2026, 11, 20)


def hist(prices: list[int] | None = None, days: int = 30, source: str = "simulated",
         seller: str | None = "s1", variant: str | None = "v1") -> dict[str, Any]:
    prices = prices or [100_00] * days
    obs = [{"date": (TODAY - dt.timedelta(days=i + 1)).isoformat(), "price_paise": p}
           for i, p in enumerate(prices)]
    return {"source": source, "announced_on": TODAY.isoformat(), "seller_id": seller,
            "variant_id": variant, "observations": obs}


def pdp(now: str = "₹80", was: str = "₹100", claimed: str = "20% off") -> dict[str, Any]:
    return page("pdp", headings=[{"level": 1, "text": "Kettle", "visible": True}],
                url="http://shop.test/products/kettle-1", amounts=[
                    {"label": "", "amount_text": now, "visible": True, "section": "Kettle",
                     "struck": False, "has_control": False, "row_text": now},
                    {"label": "", "amount_text": was, "visible": True, "section": "Kettle",
                     "struck": True, "has_control": False, "row_text": f"{was} {claimed}"}])


def fd(page_: dict[str, Any], history: dict[str, Any] | None, kind: str = "patternlab") -> Any:
    return false_discount.detect(tl(page_), "d", {"kettle-1": history} if history else {}, kind)


def test_discount_was_price_above_30_day_lowest_is_observed_high() -> None:
    # the product sold at ₹70 within the window, so a "was ₹100" claim is above the lowest
    f = fd(pdp(), hist([100_00] * 29 + [70_00]))
    assert f and f.status == "observed"
    assert "P2_prior_price_above_30_day_lowest" in f.signal_ids
    assert "history_from_simulated_feed" in f.limitations
    assert wording_problems(f) == []


def test_discount_honest_was_price_is_not_flagged() -> None:
    assert fd(pdp(), hist([100_00] * 30)) is None


def test_discount_percentage_mismatch_alone_is_low_confidence() -> None:
    f = fd(pdp(claimed="50% off"), hist([100_00] * 30))
    assert f and f.signal_ids == ["P1_claimed_percentage_mismatch"] and f.confidence == "low"


def test_discount_percentage_within_one_point_is_fine() -> None:
    assert fd(pdp(now="₹67", was="₹100", claimed="34% off"), hist([100_00] * 30)) is None


def test_discount_insufficient_history_is_not_evaluated_never_guessed() -> None:
    for h, why in ((None, "no_history"), (hist(days=20), "missing_10_of_30_days"),
                   (hist(seller=None), "seller_or_variant_unknown"),
                   (hist(variant=None), "seller_or_variant_unknown")):
        f = fd(pdp(), h)
        assert f and f.status == "not_evaluated", why
        assert f.reason == "insufficient_historical_price_data"
        assert f.confidence is None


def test_discount_simulated_history_is_refused_for_real_targets() -> None:
    ok, why = false_discount.sufficient(hist(), "third_party_public")
    assert not ok and why == "source_not_permitted"
    f = fd(pdp(), hist(), kind="third_party_public")
    assert f and f.status == "not_evaluated"


def test_discount_unknown_source_and_malformed_history_are_insufficient() -> None:
    assert false_discount.sufficient(hist(source="scraped_elsewhere"), "patternlab") == \
        (False, "source_not_permitted")
    bad = hist()
    del bad["announced_on"]
    assert false_discount.sufficient(bad, "patternlab") == (False, "malformed_history")


def test_discount_own_observations_are_accepted_for_any_target() -> None:
    ok, why = false_discount.sufficient(hist(source="own_observation"), "third_party_public")
    assert ok and why == "ok"


def test_discount_no_reduction_shown_means_nothing_to_check() -> None:
    plain = page("pdp", headings=[{"level": 1, "text": "Kettle", "visible": True}],
                 url="http://shop.test/products/kettle-1", amounts=[
                     {"label": "", "amount_text": "₹100", "visible": True, "section": "Kettle",
                      "struck": False, "has_control": False, "row_text": "₹100"}])
    assert fd(plain, hist()) is None


# ---------------- subscription trap ----------------

from checkoutlens_detect import subscription_trap  # noqa: E402
from checkoutlens_runner.journey import JourneyError, parse_journey  # noqa: E402


def acct(path: str, controls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return page("account", controls, url=f"http://shop.test/s/x{path}")


def walk(*paths: str) -> list[dict[str, Any]]:
    return [acct(p) for p in paths]


CANCEL_LINK = ctl("Cancel membership", role="link")


def test_trap_long_looping_cancellation_is_observed_high() -> None:
    pages = [acct("/account"), acct("/account/membership", [CANCEL_LINK]),
             *walk("/account/cancel", "/account/cancel/offer", "/account/cancel/talk",
                   "/account/cancel/sure_loop", "/account/cancel/offer",
                   "/account/cancel/talk", "/account/cancel/sure_loop",
                   "/account/cancel/confirm")]
    f = subscription_trap.detect(tl(*pages), "d")
    assert f and f.status == "observed" and f.confidence == "high"
    assert f.signal_ids == ["S1_cancel_not_on_account_page", "S2_cancellation_longer_than_signup",
                            "S3_retention_step_repeats"]
    assert f.signal["cancellation_steps"] == 8
    assert wording_problems(f) == []


def test_trap_long_without_loop_is_medium() -> None:
    f = subscription_trap.detect(
        tl(acct("/account", [ctl("Cancel subscription")]),
           *walk("/account/cancel", "/account/cancel/a", "/account/cancel/b",
                 "/account/cancel/c")), "d")
    assert f and f.confidence == "medium"
    assert "S3_retention_step_repeats" not in f.signal_ids
    assert "S1_cancel_not_on_account_page" not in f.signal_ids


def test_trap_single_confirmation_is_normal() -> None:
    one = subscription_trap.detect(tl(acct("/account", [ctl("Cancel subscription")]),
                                      acct("/account/cancel")), "d")
    two = subscription_trap.detect(tl(acct("/account", [ctl("Cancel subscription")]),
                                      *walk("/account/cancel", "/account/cancel/confirm")), "d")
    assert one is None and two is None


def test_trap_hidden_entry_alone_is_not_a_finding() -> None:
    assert subscription_trap.detect(
        tl(acct("/account"), acct("/account/membership", [CANCEL_LINK]),
           *walk("/account/cancel", "/account/cancel/confirm")), "d") is None


def test_trap_no_account_pages_means_not_applicable() -> None:
    assert subscription_trap.detect(tl(page("cart")), "d") is None


def test_trap_cancellation_steps_not_captured_is_not_evaluated() -> None:
    f = subscription_trap.detect(tl(acct("/account")), "d")
    assert f and f.status == "not_evaluated"
    assert f.reason == "cancellation_flow_not_observed"


def test_trap_other_targets_have_no_signup_baseline() -> None:
    pages = [acct("/account"), *walk("/account/cancel", "/account/cancel/a", "/account/cancel/b",
                                     "/account/cancel/c")]
    f = subscription_trap.detect(tl(*pages), "d", "third_party_public")
    assert f and f.status == "not_evaluated" and f.reason == "signup_flow_not_observed"


def _cancel_journey(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "journey_id": "cancel-test", "version": 1, "target": "patternlab",
        "kind": "cancellation", "boundary": "account",
        "steps": [{"op": "goto", "url": "/account", "stage": "account"},
                  {"op": "snapshot", "stage": "account"}]}
    base.update(over)
    return base


def test_cancellation_journey_rules() -> None:
    assert parse_journey(_cancel_journey()).kind == "cancellation"
    import pytest
    bad = [
        _cancel_journey(boundary="checkout_summary"),
        _cancel_journey(intended_items=[{"sku": "x", "qty": 1}]),
        _cancel_journey(steps=[{"op": "goto", "url": "/account", "stage": "cart"},
                               {"op": "snapshot", "stage": "account"}]),
        _cancel_journey(steps=[{"op": "goto", "url": "/account", "stage": "account"},
                               {"op": "click", "role": "button", "name": "Cancel"}]),
        # a checkout journey cannot use the account stage
        {**_cancel_journey(), "kind": "checkout"},
    ]
    for b in bad:
        with pytest.raises(JourneyError):
            parse_journey(b)


def test_final_cancel_request_is_always_blocked() -> None:
    from checkoutlens_runner.journey import AllowRequest
    from checkoutlens_runner.policy import DENY_PATH_RE
    assert DENY_PATH_RE.search("/s/x/account/cancel/done")
    assert not DENY_PATH_RE.search("/account/cancel/reason")
    import pytest
    with pytest.raises(ValueError):
        AllowRequest(method="POST", path="^/account/cancel/done$")
