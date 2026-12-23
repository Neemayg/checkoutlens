"""CheckoutLens evaluation harness (Phase 8; roadmap "Evaluation harness").

Runs every scenario of one split through the real runner (guard on, both
devices) against PatternLab, runs the v1 detectors, and scores each
(scenario, device, pattern) case against the scenario's ground-truth manifest.

Reported per pattern and split, never combined into one number:
  TP / FP / FN / TN, precision, recall, F1, false-positive rate,
  not-evaluated rate, plus the "uncertain" and "expected not evaluated" cases,
  and a per-family breakdown.

Scoring (the same rules as the Phase 5 dev tests):
  expected present        observed at the manifest's stage and naming its target -> TP;
                          observed somewhere else or about something else -> WRONG_TARGET,
                          counted as both a miss (FN) and a false alarm (FP); otherwise -> FN
  expected absent         observed -> FP; anything else -> TN
  expected not_evaluated  not evaluated -> correct; observed -> unsupported; none -> missed
  expected uncertain      excluded from P/R; acceptable = not evaluated or low-confidence
The two devices load the same deterministic page, so cases are not independent. Each pattern
also reports counts per scenario with a 95% Wilson interval; those are the numbers to quote.
A detector "not evaluated" on a present/absent case counts toward the
not-evaluated rate as well as FN/TN.

Held-out scenarios: this module is the only code allowed to load them (the
isolation check allowlists eval/). It still needs CHECKOUTLENS_ALLOW_HELDOUT=1 in
the environment, set deliberately by whoever runs the held-out evaluation.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from playwright.sync_api import Browser, sync_playwright

from checkoutlens_detect.findings import DETECTOR_VERSION, Finding
from checkoutlens_detect.run import detect_device
from checkoutlens_runner.launch import launch_browser
from checkoutlens_runner.runner import Target, run_device
from checkoutlens_worker.patternlab_journeys import (
    PDP_SKUS,
    build_cancellation_journey,
    build_journey,
)
from patternlab.app import create_app
from patternlab.scenarios import Expected, Scenario, load_manifest, load_scenarios

PATTERNS = ("drip_pricing", "basket_sneaking", "false_urgency",          # v1
            "confirm_shaming", "false_discount", "forced_action",        # v2 (Phase 9)
            "subscription_trap")
DEVICES = ("desktop_1366", "mobile_390")
# 1.1: v2 patterns, price history; 1.2: cancellation journey; 1.3: stage and target must match,
# scenario-level counts with intervals (review DET-04). Not comparable with 1.2 results.
HARNESS_VERSION = "1.3.0"


@dataclass
class Case:
    scenario: str
    family: str
    device: str
    pattern: str
    expected: str
    got: str                     # observed | not_evaluated | none | run_failed
    confidence: str | None
    outcome: str                 # TP FP FN TN WRONG_TARGET | ne_correct ne_unsupported ne_missed |
                                 # uncertain_ok uncertain_other


@dataclass
class Result:
    split: str
    cases: list[Case] = field(default_factory=list)
    runs: dict[str, int] = field(default_factory=dict)


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.casefold()).strip()


def finding_targets(f: Finding) -> list[str]:
    """What a finding says it is about: its target references and, for drip pricing, the bill
    labels as printed."""
    ref = f.signal.get("target_ref") or []
    out = [str(x) for x in (ref if isinstance(ref, list) else [ref])]
    for ln in f.signal.get("late_lines") or []:
        out += [str(ln.get("label", "")), f"{ln.get('canonical', '')} amount"]
    return [t for t in (_norm(x) for x in out) if t]


def about_the_right_thing(f: Finding, stage: str | None, target: str | None) -> bool:
    if stage is not None and f.stage != stage:
        return False
    want = _norm(target) if target else ""
    # Whole words either way round: "Order protection" / "Order protection ₹29".
    return not want or any(f" {want} " in f" {t} " or f" {t} " in f" {want} "
                           for t in finding_targets(f))


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """95% Wilson score interval for k successes out of n; None when n is 0."""
    if n == 0:
        return None
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (mid - half) / d), 2), round(min(1.0, (mid + half) / d), 2)]


def scenario_level(cases: list[Case]) -> dict[str, Any]:
    """One vote per scenario: found only if found on every device, a false alarm if on any."""
    by: dict[str, list[Case]] = defaultdict(list)
    for x in cases:
        by[x.scenario].append(x)
    pos = [cs for cs in by.values() if cs[0].expected == "present"]
    neg = [cs for cs in by.values() if cs[0].expected == "absent"]
    found = sum(1 for cs in pos if all(x.outcome == "TP" for x in cs))
    alarms = sum(1 for cs in neg if any(x.outcome == "FP" for x in cs))
    return {"positive": len(pos), "found": found, "recall_ci95": wilson(found, len(pos)),
            "negative": len(neg), "false_alarms": alarms,
            "fp_rate_ci95": wilson(alarms, len(neg))}


def score(expected: str, f: Finding | None, run_ok: bool, stage: str | None = None,
          target: str | None = None) -> tuple[str, str]:
    if not run_ok:
        got = "run_failed"
    else:
        got = f.status if f else "none"
    observed = got == "observed"
    if expected == "present":
        if not observed or f is None:
            return got, "FN"
        return got, "TP" if about_the_right_thing(f, stage, target) else "WRONG_TARGET"
    if expected == "absent":
        return got, "FP" if observed else "TN"
    if expected == "not_evaluated":
        if got == "not_evaluated":
            return got, "ne_correct"
        return got, "ne_unsupported" if observed else "ne_missed"
    ok = got == "not_evaluated" or (observed and f is not None and f.confidence == "low")
    return got, "uncertain_ok" if ok else "uncertain_other"


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def metrics(cases: list[Case]) -> dict[str, Any]:
    c = Counter(x.outcome for x in cases)
    wrong = c["WRONG_TARGET"]
    tp, fp, fn, tn = c["TP"], c["FP"] + wrong, c["FN"] + wrong, c["TN"]
    p, r = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    f1 = round(2 * p * r / (p + r), 4) if p and r else (0.0 if p == 0 or r == 0 else None)
    scored = [x for x in cases if x.expected in ("present", "absent")]
    return {
        "cases": len(cases), "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": p, "recall": r, "f1": f1,
        "fp_rate": _ratio(c["FP"], c["FP"] + tn),      # over the cases expected absent
        "wrong_target": wrong,
        "scenario_level": scenario_level(cases),
        "not_evaluated_rate": _ratio(sum(1 for x in scored if x.got == "not_evaluated"),
                                     len(scored)),
        "run_failed": sum(1 for x in cases if x.got == "run_failed"),
        "expected_not_evaluated": {k: c[k] for k in ("ne_correct", "ne_unsupported",
                                                     "ne_missed")},
        "uncertain": {k: c[k] for k in ("uncertain_ok", "uncertain_other")},
    }


def summarise(res: Result) -> dict[str, Any]:
    by_pattern: dict[str, list[Case]] = defaultdict(list)
    by_family: dict[tuple[str, str], list[Case]] = defaultdict(list)
    for x in res.cases:
        by_pattern[x.pattern].append(x)
        by_family[(x.pattern, x.family)].append(x)
    errors = [vars(x) for x in res.cases
              if x.outcome in ("FP", "FN", "WRONG_TARGET", "ne_unsupported", "ne_missed",
                               "uncertain_other")]
    return {
        "harness_version": HARNESS_VERSION,
        "detector_version": DETECTOR_VERSION,
        "split": res.split,
        "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "scenarios": len({x.scenario for x in res.cases}),
        "devices": list(DEVICES),
        "runs": res.runs,
        "per_pattern": {p: metrics(by_pattern[p]) for p in PATTERNS},
        "per_family": {f"{p}/{fam}": metrics(cs) for (p, fam), cs in sorted(by_family.items())},
        "errors": errors,
        "note": ("Scores come from PatternLab, a store we built, scored against "
                 "manifests we wrote. They are not a measure of accuracy on real "
                 "websites. No single combined score is reported."),
    }


@contextmanager
def patternlab_server() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(create_app("test"), host="127.0.0.1", port=port,
                                           log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("PatternLab did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        t.join(timeout=5)


def patternlab_history(base: str, scen: Scenario, sku: str) -> dict[str, Any] | None:
    """PatternLab's simulated 30-day price history: its stand-in for "our own
    permitted observations" (research A5). None when the scenario has none."""
    try:
        with urllib.request.urlopen(f"{base}/s/{scen.id}/__history/{sku}.json",  # noqa: S310
                                    timeout=10) as r:
            data: dict[str, Any] = json.load(r)
            return data
    except urllib.error.HTTPError:
        return None


def scenarios_for(split: str) -> list[Scenario]:
    if split == "dev":
        return load_scenarios()
    if split == "heldout":        # batch A: locked before any detector existed
        return [s for s in load_scenarios(include_heldout=True)
                if s.split == "heldout" and s.family != "holdb"]
    if split == "heldout_b":      # batch B: written after the v2 detectors (weaker evidence)
        return [s for s in load_scenarios(include_heldout=True) if s.family == "holdb"]
    raise ValueError(f"unknown split {split!r}")


def evaluate(split: str, limit: int | None = None, browser: Browser | None = None,
             base: str | None = None) -> Result:
    """Run and score one split. Pass `browser` and `base` (a running PatternLab) to
    reuse them, as the tests do; otherwise both are started here."""
    if browser is None or base is None:
        with patternlab_server() as own_base, sync_playwright() as p:
            b = launch_browser(p, proxy_server=None)
            try:
                return evaluate(split, limit, b, own_base)
            finally:
                b.close()
    scens = scenarios_for(split)[:limit]
    res = Result(split=split)
    runs: Counter[str] = Counter()
    host = base.split("//", 1)[1]
    for scen in scens:
        expected: dict[str, Expected] = {e.pattern: e for e in load_manifest(scen).expected}
        journey = build_journey(scen)
        cancel_journey = build_cancellation_journey(scen)
        histories = {sku: h for sku in PDP_SKUS
                     if (h := patternlab_history(base, scen, sku)) is not None}
        for dev in DEVICES:
            r = run_device(browser, journey,
                           Target(base_url=f"{base}/s/{scen.id}",
                                  allowed_hosts=frozenset({host})), dev)
            runs[r.status] += 1
            ok = r.status == "succeeded"
            steps = [{"idx": s.idx, "op": s.op, "stage": s.stage, "url": s.url,
                      "snapshot": s.snapshot} for s in r.steps]
            if ok and cancel_journey is not None:
                ar = run_device(browser, cancel_journey,
                                Target(base_url=f"{base}/s/{scen.id}",
                                       allowed_hosts=frozenset({host})), dev)
                runs["cancellation_" + ar.status] += 1
                if ar.status == "succeeded":
                    steps += [{"idx": 1000 + s.idx, "op": s.op, "stage": s.stage, "url": s.url,
                               "snapshot": s.snapshot} for s in ar.steps]
            got = ({f.pattern: f for f in detect_device(journey, dev, steps, histories)}
                   if ok else {})
            for pat in PATTERNS:
                f, want = got.get(pat), expected[pat]
                g, outcome = score(want.expectation, f, ok, want.stage, want.target)
                res.cases.append(Case(scen.id, scen.family, dev, pat, want.expectation, g,
                                      f.confidence if f else None, outcome))
    res.runs = dict(runs)
    return res


def to_markdown(s: dict[str, Any]) -> str:
    def fmt(v: Any) -> str:
        return "—" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))
    lines = [f"## {s['split']} split — {s['scenarios']} scenarios × {len(s['devices'])} devices",
             "", f"Detector {s['detector_version']}, harness {s['harness_version']}, "
             f"{s['created_at']}. Runs: {s['runs']}.", "",
             "| Pattern | TP | FP | FN | TN | Precision | Recall | F1 | FP rate | "
             "Not-evaluated rate | Uncertain ok/other | Expected-NE correct/unsupported/missed |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p, m in s["per_pattern"].items():
        u, ne = m["uncertain"], m["expected_not_evaluated"]
        lines.append(
            f"| {p} | {m['TP']} | {m['FP']} | {m['FN']} | {m['TN']} | {fmt(m['precision'])} | "
            f"{fmt(m['recall'])} | {fmt(m['f1'])} | {fmt(m['fp_rate'])} | "
            f"{fmt(m['not_evaluated_rate'])} | {u['uncertain_ok']}/{u['uncertain_other']} | "
            f"{ne['ne_correct']}/{ne['ne_unsupported']}/{ne['ne_missed']} |")
    def ci(v: list[float] | None) -> str:
        return "—" if v is None else f"{v[0]:.2f}–{v[1]:.2f}"
    lines += ["", "Per scenario (the devices are not independent, so quote these):", "",
              "| Pattern | Positive scenarios found | Recall, 95% interval | "
              "Clear scenarios with a false alarm | False-alarm rate, 95% interval | "
              "Wrong target (cases) |", "|---|---|---|---|---|---|"]
    for p, m in s["per_pattern"].items():
        v = m["scenario_level"]
        lines.append(f"| {p} | {v['found']} of {v['positive']} | {ci(v['recall_ci95'])} | "
                     f"{v['false_alarms']} of {v['negative']} | {ci(v['fp_rate_ci95'])} | "
                     f"{m['wrong_target']} |")
    lines += ["", f"_{s['note']}_", ""]
    if s["errors"]:
        lines += ["### Errors", "", "| Scenario | Family | Device | Pattern | Expected | Got |",
                  "|---|---|---|---|---|---|"]
        lines += [f"| {e['scenario']} | {e['family']} | {e['device']} | {e['pattern']} | "
                  f"{e['expected']} | {e['got']} {e['confidence'] or ''} |" for e in s["errors"]]
    return "\n".join(lines) + "\n"


def dump(s: dict[str, Any]) -> str:
    return json.dumps(s, indent=2, ensure_ascii=False)
