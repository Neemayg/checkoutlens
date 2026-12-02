"""T2.5: held-out scenarios are unreachable from detector code and tests."""

import os
from pathlib import Path

import check_heldout_isolation as guard

ROOT = Path(__file__).resolve().parents[1]


def test_t2_5_no_heldout_references_outside_allowlist() -> None:
    assert guard.violations() == []


def test_t2_5_guard_catches_a_leak() -> None:
    leak = ROOT / "worker" / "checkoutlens_core" / "_leak_probe.py"
    leak.write_text("load_scenarios(include_heldout=True)\n")
    try:
        assert any("_leak_probe.py" in v for v in guard.violations())
    finally:
        leak.unlink()


def test_t2_5_ci_never_enables_heldout() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "CHECKOUTLENS_ALLOW_HELDOUT" not in ci
    assert os.environ.get("CHECKOUTLENS_ALLOW_HELDOUT") != "1"
