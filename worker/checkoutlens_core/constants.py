"""Fixed wording rules. Changing these is a reviewed decision, not a refactor.

Source: research/task-003-decision.md v1.1 (change C2) and research §6.
"""

from typing import Final

DISCLAIMER: Final[str] = (
    "Technical observations and evidence only. Not legal advice. "
    "Not an audit certificate or a determination of regulatory compliance. "
    "Findings are signals requiring human review."
)

# Words CheckoutLens output must never use about a site. Matched as whole words,
# case-insensitive. Longer phrases first so "non-compliant" is reported once.
BANNED_TERMS: Final[tuple[str, ...]] = (
    "non-compliant",
    "violation",
    "violates",
    "illegal",
    "unlawful",
    "breach",
    "certified",
    "compliant",
    # Legal-conclusion wording (review DET-09): CheckoutLens never says a law was broken.
    "prohibited",
    "contravene",
    "contravenes",
    "contravention",
    "offence",
    "offense",
    "liable",
    "guilty",
    "unfair trade practice",
    "गैरकानूनी",
    "अवैध",
    "उल्लंघन",
)

FINDING_STATUS_OBSERVED: Final[str] = "observed — needs review"
