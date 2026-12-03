"""Timer parser (Phase 4, task 4). Reads what a countdown shows at one moment.

Whether a timer restarts or resets is decided later (Phase 5) by comparing
readings across sessions and clock changes; this module only parses one text.
"""

import re
from dataclasses import dataclass

CLOCK_RE = re.compile(r"\b(?:(?P<d>\d+)\s*d\s+)?(?:(?P<h>\d{1,2}):)?(?P<m>\d{1,2}):(?P<s>\d{2})\b")
URGENCY_RE = re.compile(r"\b(ends? in|ending in|hurry|only|left|expires?|last chance|"
                        r"sale ends|deal ends|offer ends|time left)\b", re.IGNORECASE)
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
        return Timer(text, ctx, None, bool(URGENCY_RE.search(ctx)), True) \
            if ENDED_RE.search(text) else None
    after = text[m.end():m.end() + 4].strip().upper()
    if after.startswith(("AM", "PM")):
        return None                     # a clock time, not a countdown
    if not URGENCY_RE.search(ctx):
        return None
    d, h = int(m.group("d") or 0), int(m.group("h") or 0)
    mins, secs = int(m.group("m")), int(m.group("s"))
    if secs > 59 or (h and mins > 59):
        return None
    return Timer(text, ctx, ((d * 24 + h) * 60 + mins) * 60 + secs, True, False)
