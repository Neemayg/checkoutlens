"""Timer parser (Phase 4, task 4). Reads what a countdown shows at one moment.

Whether a timer restarts or resets is decided later (Phase 5) by comparing
readings across sessions and clock changes; this module only parses one text.
"""

import re
from dataclasses import dataclass

CLOCK_RE = re.compile(r"(?<![\d:.])(?:(?P<d>\d+)\s*d(?:ays?)?[\s,:]*)?"
                      r"(?:(?P<h>\d{1,2})\s?:\s?)?(?P<m>\d{1,2})\s?:\s?(?P<s>\d{2})(?![\d:])", re.I)
# "Your cart is reserved for 09:35", "09:58 minutes": how shops word a cart timer. A delivery slot
# or a table is reserved for a time of day, so those are left out.
HOLD_RE = re.compile(r"\b(?:cart|basket|bag|order|items?)\b[^.]{0,40}\b(?:reserved|held|"
                     r"prioriti[sz]ed)\s+for\b|\bitems?\s+reserved\b|\bwithin\b|"
                     r"\blimited\s+time\b", re.I)
SLOT_RE = re.compile(r"\b(?:slot|table|appointment|deliver\w*|pick\s*-?up)\b", re.I)
# A clock with seconds has the shape of a countdown even without wording, unless it is a stamp,
# after a date, or in a text about when something happened.
STAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T\s]*$|\d{1,2}[/.]\d{1,2}[/.]\d{2,4}[\s,]*$|"
                      r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s,]+[\d\s,]*$",
                      re.I)
PAST_RE = re.compile(r"\b(?:placed|ordered|updated|posted|created|paid|duration|length|video|"
                     r"runtime)\b", re.I)
URGENCY_RE = re.compile(r"\b(ends? in|ending in|hurry|only|left|expires?|last chance|"
                        r"sale ends|deal ends|offer ends|time left)\b", re.IGNORECASE)
# "2h 15m", "3 hrs", "45 minutes 10 s": unit-style countdowns (review DET-08).
UNIT_RE = re.compile(r"(?<!\d)(\d+)\s*:?\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|"
                     r"secs?|s)(?![a-z])", re.IGNORECASE)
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


RANGE_AFTER_RE = re.compile(r"^\s*(?:-|–|to)\s*\d")


def _from_units(text: str) -> tuple[int | None, bool] | None:
    """(seconds or None if garbled, has the shape of a running countdown) from "2 hrs 5 min"."""
    found = [(int(n), u[0].lower()) for n, u in UNIT_RE.findall(text)]
    if not found:
        return None
    kinds = {k for _, k in found}
    shape = len(kinds) >= 3 or (len(kinds) == 2 and "s" in kinds)
    top = "dhms".index(min(kinds, key="dhms".index))
    limit = {"d": 1000, "h": 24, "m": 60, "s": 60}
    # Flip-style timers keep several digits per place in the page ("4411Minutes"): unreadable.
    if len(found) != len(kinds) or any(
            n >= limit[k] and "dhms".index(k) > top or n >= 1000 for n, k in found):
        return None, shape
    return sum(n * UNIT_SECONDS[k] for n, k in found), shape


def parse_timer(text: str, context: str = "") -> Timer | None:
    """A countdown reading from `text`, or None if it isn't one.

    A clock-like token is read as a countdown when the wording around it signals one ("ends
    in", "left", "cart reserved for"), or when it has seconds and is not a date stamp. Times of
    day ("11:59 PM") and time ranges are not countdowns and return None, as do bare numbers.
    Whether a reading really counts down is tested by the runner's probe, not here.
    """
    ctx = context or text
    m = CLOCK_RE.search(text)
    if not m:
        if ENDED_RE.search(text):
            return Timer(text, ctx, None, bool(URGENCY_RE.search(ctx)), True)
        units = _from_units(text)
        if units is not None:
            secs, shape = units
            if UNIT_COUNTDOWN_WORDING_RE.search(text) or (shape and not PAST_RE.search(text)):
                return Timer(text, ctx, secs, True, False)
        if re.search(r"\d", text) and ENDS_WORDING_RE.search(ctx):
            # An end is promised and a number is shown, but not in a form we can read as a
            # countdown: reported as not evaluated by the detector, never as "no timer".
            return Timer(text, ctx, None, True, False)
        return None
    before, after = text[:m.start()], text[m.end():]
    if after[:4].strip().upper().startswith(("AM", "PM")) or RANGE_AFTER_RE.match(after):
        return None                     # a clock time or a time range, not a countdown
    if CLOCK_TIME_BEFORE_RE.search(before):
        return None                     # "ends at 23:59": a time of day, not time remaining
    worded = bool(URGENCY_RE.search(ctx)) or (
        bool(HOLD_RE.search(ctx)) and not SLOT_RE.search(ctx))
    if not worded and (m.group("h") is None or STAMP_RE.search(before) or PAST_RE.search(ctx)):
        return None
    d, h = int(m.group("d") or 0), int(m.group("h") or 0)
    mins, secs = int(m.group("m")), int(m.group("s"))
    if secs > 59 or (h and mins > 59):
        return None
    return Timer(text, ctx, ((d * 24 + h) * 60 + mins) * 60 + secs, True, False)
