"""Timer parser (Phase 4, task 4). Reads what a countdown shows at one moment.

Whether a timer restarts or resets is decided later (Phase 5) by comparing
readings across sessions and clock changes; this module only parses one text.
"""

import re
from dataclasses import dataclass

CLOCK_RE = re.compile(r"\b(?:(?P<d>\d+)\s*d\s+)?(?:(?P<h>\d{1,2}):)?(?P<m>\d{1,2}):(?P<s>\d{2})\b")
URGENCY_RE = re.compile(r"\b(ends? in|ending in|hurry|only|left|expires?|last chance|"
                        r"sale ends|deal ends|offer ends|time left)\b", re.IGNORECASE)
# "2h 15m", "3 hrs", "45 minutes 10 s": unit-style countdowns (review DET-08).
UNIT_RE = re.compile(r"\b(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b",
                     re.IGNORECASE)
UNIT_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
# "ends at 23:59", "until 18:00", "by 23:59": a deadline as a time of day, not a countdown.
CLOCK_TIME_BEFORE_RE = re.compile(r"\b(at|by|until|till|before|on)\s*$", re.IGNORECASE)
# Wording that promises an end, with a number, which we could not read as a countdown.
ENDS_WORDING_RE = re.compile(
    r"\b(ends? in|ending in|expires? in|expiring in|time left|remaining)\b", re.IGNORECASE)
# Unit-style durations count as a countdown only with explicit remaining-time wording; "valid
# for 7 days only", "delivery in 3 hrs" and "updated 5 min ago" are static durations.
UNIT_COUNTDOWN_WORDING_RE = re.compile(
    r"\b(ends? in|ending in|expires? in|expiring in|time left|left|remaining)\b", re.IGNORECASE)
ENDED_RE = re.compile(r"\b(ended|expired|sale over)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Timer:
    text: str
    context: str
    remaining_s: int | None      # countdown value shown, if it is a countdown
    urgency_wording: bool
    ended: bool


def parse_timer(text: str, context: str = "") -> Timer | None:
    """A countdown reading from `text`, or None if it isn't one.

    A clock-like token is read as a countdown only when the wording around it
    signals one ("ends in", "left", ...). Times of day ("11:59 PM") are not
    countdowns and return None, as do bare numbers.
    """
    ctx = context or text
    m = CLOCK_RE.search(text)
    if not m:
        if ENDED_RE.search(text):
            return Timer(text, ctx, None, bool(URGENCY_RE.search(ctx)), True)
        units = UNIT_RE.findall(text)
        if units and UNIT_COUNTDOWN_WORDING_RE.search(text):
            secs = sum(int(n) * UNIT_SECONDS[u[0].lower()] for n, u in units)
            return Timer(text, ctx, secs, True, False)
        if re.search(r"\d", text) and ENDS_WORDING_RE.search(ctx):
            # An end is promised and a number is shown, but not in a form we can read as a
            # countdown: reported as not evaluated by the detector, never as "no timer".
            return Timer(text, ctx, None, True, False)
        return None
    after = text[m.end():m.end() + 4].strip().upper()
    if after.startswith(("AM", "PM")):
        return None                     # a clock time, not a countdown
    if CLOCK_TIME_BEFORE_RE.search(text[:m.start()]):
        return None                     # "ends at 23:59": a time of day, not time remaining
    if not URGENCY_RE.search(ctx):
        return None
    d, h = int(m.group("d") or 0), int(m.group("h") or 0)
    mins, secs = int(m.group("m")), int(m.group("s"))
    if secs > 59 or (h and mins > 59):
        return None
    return Timer(text, ctx, ((d * 24 + h) * 60 + mins) * 60 + secs, True, False)
