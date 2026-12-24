"""Timer behaviour (research A3, v1.1). Reports what a countdown does; never that
urgency is "false" or "confirmed". The server is never visible, so U4 is always
attached.

Signals (from the runner's timer probe):
- U1 resets across sessions: a fresh session a few seconds later implies a
  later deadline (the countdown starts again);
- U2 continues or restarts after its displayed expiry, with the page clock
  moved past zero;
- U3 the countdown changed or restarted while the offer stayed the same.
Clock limit: if moving the page clock does not move the countdown (for
example it runs in a Web Worker or comes from the server), U2/U3 are not
evaluated rather than guessed.
"""

from typing import Any

from checkoutlens_extract.timeline import Timeline

from .findings import Finding, not_evaluated, observed

NAME = "timer_behaviour"
U1_MIN_SHIFT_S = 2.0
U4 = "U4_server_expiry_not_verified"
# A reset across sessions alone fits a legitimate per-session reservation
# (e.g. "cart held for 10 minutes"), which also keeps the same offer across
# sessions. Without U2 the observation stays low confidence.
SESSION_RESET_ONLY = "session_reset_may_be_legitimate_reservation"


def detect(tl: Timeline, device: str, probes: list[dict[str, Any]]) -> Finding | None:
    timers_seen = any(t.remaining_s is not None for sp in tl.pages for t in sp.page.timers)
    unreadable = any(t.remaining_s is None and t.urgency_wording and not t.ended
                     for sp in tl.pages for t in sp.page.timers)
    probed = [p for p in probes if p.get("status") == "probed"]
    if not probed:
        if timers_seen:
            return not_evaluated("false_urgency", NAME, device, "no_timer_probe",
                                 limitations=[U4])
        if unreadable:
            return not_evaluated(
                "false_urgency", NAME, device, "timer_text_not_parsed", limitations=[U4],
                explanation={"why": "The page words an ending time with a number, but it is not "
                             "in a form this check can read as a countdown, so no behaviour "
                             "could be tested."})
        return None
    p = probed[0]
    ticks = p.get("ticks_within_session")
    if ticks is False and p.get("clock", {}).get("controlled") is not True:
        # The number did not count down while we watched and moving the page clock did not move
        # it: a time of day, a fixed label, or a countdown too coarse to see. A "reset across
        # sessions" worked out from it would be an artefact.
        return not_evaluated(
            "false_urgency", NAME, device, "reading_does_not_count_down", limitations=[U4],
            signal={"probe": p},
            explanation={"why": "The number on the page did not count down while it was "
                         "watched. It may be a time of day, a fixed label, or a countdown "
                         "shown too coarsely to see change, so no reset can be inferred."})
    shift = p.get("deadline_shift_s")
    # A reading in whole minutes stays the same for up to a minute, which looks like a later
    # deadline in the second session: U1 needs a reading that was seen to count down.
    u1 = shift is not None and shift >= U1_MIN_SHIFT_S and ticks is not False
    clock = p.get("clock", {})
    controlled = clock.get("controlled") is True
    after = clock.get("after_expiry_remaining_s")
    u2 = controlled and after is not None and after > 0 and not clock.get("ended_shown")
    u3 = (u2 and bool(clock.get("offer_same_after_expiry"))) or \
        (u1 and bool(p.get("offer_same_across_sessions")))
    limitations = [U4]
    if not controlled:
        limitations.append("U2_not_evaluated_clock_does_not_drive_timer")
    signals = [s for s, on in (("U1_resets_across_sessions", u1),
                               ("U2_restarts_after_client_expiry", u2),
                               ("U3_changes_without_offer_change", u3)) if on]
    if not signals:
        if not controlled:
            return not_evaluated(
                "false_urgency", NAME, device, "clock_does_not_drive_timer",
                limitations=limitations, signal={"probe": p},
                explanation={"why": "Moving the page clock did not move the countdown (it may "
                             "run in a worker or come from the server), so behaviour after "
                             "expiry could not be tested. No reset across sessions was seen."})
        return None
    why = []
    if u1:
        why.append(f"A fresh session {p.get('gap_s')} s later showed a deadline "
                   f"{shift} s later (the countdown starts again per session).")
    if u2:
        why.append(f"With the page clock moved past zero, the countdown showed {after} s "
                   "again instead of ending.")
    if u3:
        why.append("The price and offer text stayed the same while the countdown changed.")
    confidence = "medium"
    if not u2:
        confidence = "low"
        limitations.append(SESSION_RESET_ONLY)
        why.append("The countdown was not seen to continue past its own expiry, so a "
                   "legitimate per-session reservation timer is not ruled out.")
    return observed(
        "false_urgency", NAME, device, confidence=confidence, stage="pdp", signal_ids=signals,
        limitations=limitations, signal={"probe": p, "target_ref": "countdown"},
        explanation={
            "what": f"A countdown showing {p['session_a']['remaining_s']} s was on the page.",
            "why": " ".join(why),
            "expected": "Urgency claims are expected to be accurate (Guidelines for Prevention "
                        "and Regulation of Dark Patterns, 2023: false urgency, Annexure 1(1)).",
            "cannot_conclude": "Whether the server enforces any deadline, and whether the "
                               "offer is actually time-limited.",
            "exceptions_checked": ["per-session reservation timers can reset legitimately: "
                                   "needs review"]},
        evidence=[{"stage": "pdp", "probe": "two sessions and a controlled clock"}])
