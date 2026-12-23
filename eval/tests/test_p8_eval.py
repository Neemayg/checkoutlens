"""Phase 8: the evaluation harness's scoring rules, arithmetic and output."""

from types import SimpleNamespace
from typing import Any

import pytest
from playwright.sync_api import Browser

from checkoutlens_eval.harness import (
    PATTERNS,
    Case,
    Result,
    evaluate,
    metrics,
    score,
    summarise,
    to_markdown,
    wilson,
)


def _f(status: str = "observed", confidence: str | None = "high") -> Any:
    return SimpleNamespace(status=status, confidence=confidence, stage="checkout_summary",
                           signal={"target_ref": ["fee"],
                                   "late_lines": [{"label": "Handling fee", "canonical": "fee"}]})


def test_a_finding_about_the_wrong_thing_is_not_a_hit() -> None:
    """Review DET-04: the stage and target in the manifest have to match."""
    assert score("present", _f(), True, "checkout_summary", "Handling fee")[1] == "TP"
    assert score("present", _f(), True, "cart", "Handling fee")[1] == "WRONG_TARGET"
    assert score("present", _f(), True, "checkout_summary", "Packaging charge")[1] \
        == "WRONG_TARGET"
    m = metrics([_case("present", "observed", "WRONG_TARGET")])
    assert (m["TP"], m["FP"], m["FN"]) == (0, 1, 1) and m["recall"] == 0.0


def test_scenario_level_counts_and_intervals() -> None:
    assert wilson(0, 0) is None
    assert wilson(1, 1) == [0.21, 1.0] and wilson(3, 3) == [0.44, 1.0]   # as in the review
    a, b = _case("present", "observed", "TP"), _case("present", "none", "FN")
    both = metrics([a, a])["scenario_level"]
    assert (both["positive"], both["found"]) == (1, 1)       # two devices, one scenario
    assert metrics([a, b])["scenario_level"]["found"] == 0   # found on one device only


@pytest.mark.parametrize("expected,f,ok,outcome", [
    ("present", _f(), True, "TP"),
    ("present", None, True, "FN"),
    ("present", _f("not_evaluated", None), True, "FN"),
    ("present", _f(), False, "FN"),                       # a failed run never scores as found
    ("absent", _f(), True, "FP"),
    ("absent", None, True, "TN"),
    ("absent", _f("not_evaluated", None), True, "TN"),
    ("not_evaluated", _f("not_evaluated", None), True, "ne_correct"),
    ("not_evaluated", _f(), True, "ne_unsupported"),
    ("not_evaluated", None, True, "ne_missed"),
    ("uncertain", _f(confidence="low"), True, "uncertain_ok"),
    ("uncertain", _f("not_evaluated", None), True, "uncertain_ok"),
    ("uncertain", _f(confidence="high"), True, "uncertain_other"),
    ("uncertain", None, True, "uncertain_other"),
])
def test_scoring_rules(expected: str, f: Any, ok: bool, outcome: str) -> None:
    assert score(expected, f, ok)[1] == outcome


def _case(expected: str, got: str, outcome: str, pattern: str = "drip_pricing") -> Case:
    return Case("sc", "base", "d", pattern, expected, got, None, outcome)


def test_metrics_arithmetic() -> None:
    cs = ([_case("present", "observed", "TP")] * 8 + [_case("present", "none", "FN")] * 2
          + [_case("absent", "observed", "FP")] * 2 + [_case("absent", "none", "TN")] * 18
          + [_case("absent", "not_evaluated", "TN")] * 2)
    m = metrics(cs)
    assert (m["TP"], m["FP"], m["FN"], m["TN"]) == (8, 2, 2, 20)
    assert m["precision"] == 0.8 and m["recall"] == 0.8 and m["f1"] == 0.8
    assert m["fp_rate"] == round(2 / 22, 4)
    assert m["not_evaluated_rate"] == round(2 / 32, 4)


def test_metrics_with_no_positives_are_undefined_not_zero() -> None:
    m = metrics([_case("absent", "none", "TN")] * 5)
    assert m["precision"] is None and m["recall"] is None and m["f1"] is None
    assert m["fp_rate"] == 0.0


def test_summary_has_no_combined_score_and_lists_errors() -> None:
    res = Result("dev", [_case("present", "none", "FN"), _case("absent", "none", "TN")])
    s = summarise(res)
    assert set(s["per_pattern"]) == set(PATTERNS)
    assert not any(k in s for k in ("accuracy", "overall", "score", "f1"))
    assert len(s["errors"]) == 1 and s["errors"][0]["outcome"] == "FN"
    md = to_markdown(s)
    assert "not a measure of accuracy on real websites" in md and "| drip_pricing |" in md


def test_small_dev_run_end_to_end(browser: Browser, patternlab_url: str) -> None:
    """Three dev scenarios through the real runner and detectors."""
    res = evaluate("dev", limit=3, browser=browser, base=patternlab_url)
    assert res.runs.get("succeeded") == 6
    assert len(res.cases) == 3 * 2 * len(PATTERNS)
    assert {c.outcome for c in res.cases} <= {"TP", "FP", "FN", "TN", "ne_correct",
                                             "ne_unsupported", "ne_missed", "uncertain_ok",
                                             "uncertain_other"}
    assert not [c for c in res.cases if c.outcome in ("FP", "FN", "WRONG_TARGET")]
