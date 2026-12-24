"""Subscription trap (research A2; named pattern of the 2023 Guidelines): cancelling takes
much more effort than signing up. Checked on PatternLab only in this phase, from a
cancellation journey that walks the steps up to the page offering the final cancel
action and never completes it.

Signals:
- S1 the account page has no cancel control; the way to cancel is found on another page;
- S2 cancelling takes at least three more steps than signing up (steps = cancellation
  pages shown before the final cancel action);
- S3 a retention page is shown again (the cancellation loops back on itself).
S2 is required for a finding; S1 and S3 support it. S2 + S3 is high confidence, S2 alone
medium. A single "are you sure?" confirmation is normal and is not a signal.
The sign-up side is a stated baseline: PatternLab's sign-up is one step (documented in
its account page). For any other target the sign-up steps were not observed, so the check
is "not evaluated" rather than guessed.
"""

import re
from collections import Counter
from urllib.parse import urlsplit

from checkoutlens_extract.timeline import Timeline

from .findings import Finding, not_evaluated, observed

NAME = "subscription_trap"
EXTRA_STEPS = 3
SIGNUP_STEPS_PATTERNLAB = 1
CANCEL_PATH_RE = re.compile(r"/account/cancel(/|$)")
CANCEL_CONTROL_RE = re.compile(r"\bcancel\b", re.IGNORECASE)


def _path(url: str) -> str:
    return urlsplit(url).path.rstrip("/") or "/"


def detect(tl: Timeline, device: str, target_kind: str = "patternlab") -> Finding | None:
    acct = [sp for sp in tl.pages if sp.stage == "account"]
    if not acct:
        return None
    cancel_pages = [sp for sp in acct if CANCEL_PATH_RE.search(_path(sp.url))]
    if not cancel_pages:
        return not_evaluated(
            NAME, NAME, device, "cancellation_flow_not_observed", stage="account",
            explanation={"why": "The account pages were captured, but the cancellation steps "
                                "were not, so their number could not be compared."})
    if target_kind != "patternlab":
        return not_evaluated(
            NAME, NAME, device, "signup_flow_not_observed", stage="account",
            explanation={"why": "The cancellation steps were counted, but the sign-up steps "
                                "were not observed on this target, so there is nothing to "
                                "compare them with."})
    steps = len(cancel_pages)
    paths = Counter(_path(sp.url) for sp in cancel_pages)
    repeated = sorted(p for p, n in paths.items() if n > 1)
    home = next((sp for sp in acct if _path(sp.url).endswith("/account")), None)
    home_has_cancel = bool(home and any(
        c.visible and c.role in ("button", "link") and CANCEL_CONTROL_RE.search(c.name)
        for c in home.page.controls))
    entry = next((c.name for sp in acct if sp is not home for c in sp.page.controls
                  if c.visible and c.role in ("button", "link")
                  and CANCEL_CONTROL_RE.search(c.name)), None)
    signals: list[str] = []
    if home is not None and not home_has_cancel and entry:
        signals.append("S1_cancel_not_on_account_page")
    if steps >= SIGNUP_STEPS_PATTERNLAB + EXTRA_STEPS:
        signals.append("S2_cancellation_longer_than_signup")
    if repeated:
        signals.append("S3_retention_step_repeats")
    if "S2_cancellation_longer_than_signup" not in signals:
        return None
    final = cancel_pages[-1]
    evidence = [{"stage": "account", "control": entry}] if entry else []
    last_control = next((c.name for c in reversed(final.page.controls)
                         if c.visible and c.role == "button"), None)
    if last_control:
        evidence.append({"stage": "account", "control": last_control})
    return observed(
        NAME, NAME, device,
        confidence="high" if "S3_retention_step_repeats" in signals else "medium",
        stage="account", signal_ids=signals,
        limitations=["signup_baseline_is_patternlab_documented"],
        signal={"target_ref": "cancel subscription", "cancellation_steps": steps,
                "signup_steps": SIGNUP_STEPS_PATTERNLAB, "repeated_pages": repeated,
                "entry_control": entry, "cancel_on_account_page": home_has_cancel},
        explanation={
            "what": f"Cancelling the subscription took {steps} steps to reach the final "
                    f"cancel action; signing up takes {SIGNUP_STEPS_PATTERNLAB}.",
            "why": ("The cancellation path is much longer than the sign-up path"
                    + (", and a retention page is shown again" if repeated else "")
                    + (", and the account page has no cancel option" if
                       "S1_cancel_not_on_account_page" in signals else "") + "."),
            "expected": ("Cancelling is not expected to be complex, lengthy or hidden "
                         "(Guidelines for Prevention and Regulation of Dark Patterns, 2023 "
                         "— subscription trap, Annexure 1(5))."),
            "cannot_conclude": ("Whether the extra steps are needed, for example to confirm "
                                "identity or settle an account."),
            "exceptions_checked": ["single_confirmation_step: not the cause",
                                   "cancel_control_on_account_page: "
                                   + ("yes" if home_has_cancel else "no")]},
        evidence=evidence)
