"""Guard against accusatory or over-claiming language in generated output."""

import re
from dataclasses import dataclass

from .constants import BANNED_TERMS

_PATTERN = re.compile(
    r"(?<![\w-])(" + "|".join(re.escape(t) for t in BANNED_TERMS) + r")(?![\w-])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BannedTermHit:
    term: str
    start: int


def find_banned_terms(text: str) -> list[BannedTermHit]:
    """Return every banned term in ``text`` (whole words, case-insensitive)."""
    return [BannedTermHit(m.group(1).lower(), m.start()) for m in _PATTERN.finditer(text)]


def assert_clean(text: str) -> None:
    """Raise ValueError if ``text`` contains a banned term."""
    hits = find_banned_terms(text)
    if hits:
        terms = ", ".join(sorted({h.term for h in hits}))
        raise ValueError(f"Banned wording in output: {terms}")
