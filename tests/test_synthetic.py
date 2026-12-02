"""Synthetic data list contains only clearly fake values."""

import re

from checkoutlens_core.synthetic import is_synthetic, synthetic_values


def test_synthetic_values_loaded() -> None:
    assert is_synthetic("+91 00000 00001")
    assert not is_synthetic("+91 9" + "8765 43210")


def test_no_real_looking_contacts() -> None:
    for v in synthetic_values():
        if "@" in v:
            assert v.endswith("@example.com"), v
        if v.startswith("+91"):
            # Real Indian mobile numbers start with 6-9; ours use the invalid 00000 series.
            assert re.fullmatch(r"\+91 00000 \d{5}", v), v
