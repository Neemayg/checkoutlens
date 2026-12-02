"""T0.2 and T0.3: wording guard and disclaimer."""

import pytest

from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_core.wording import assert_clean, find_banned_terms

V11_DISCLAIMER = (
    "Technical observations and evidence only. Not legal advice. "
    "Not an audit certificate or a determination of regulatory compliance. "
    "Findings are signals requiring human review."
)


def test_t0_2_banned_fixture_is_flagged() -> None:
    text = "This checkout is a violation, the site is non-compliant and certified unsafe."
    terms = [h.term for h in find_banned_terms(text)]
    assert terms == ["violation", "non-compliant", "certified"]
    with pytest.raises(ValueError):
        assert_clean(text)


def test_t0_2_clean_fixture_passes() -> None:
    text = "Pattern observed — needs review. A ₹49 handling fee first appeared at the summary."
    assert find_banned_terms(text) == []
    assert_clean(text)


def test_t0_2_case_insensitive_and_whole_word() -> None:
    assert [h.term for h in find_banned_terms("ILLEGAL and Breach")] == ["illegal", "breach"]
    # "compliance"/"certificate" are not banned; only the exact words are.
    assert find_banned_terms("regulatory compliance; audit certificate") == []


def test_t0_3_disclaimer_exact_and_clean() -> None:
    assert DISCLAIMER == V11_DISCLAIMER
    assert find_banned_terms(DISCLAIMER) == []
