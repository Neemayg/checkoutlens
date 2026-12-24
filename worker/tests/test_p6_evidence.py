"""Phase 6: evidence crops and hashes, the confidence rubric, and the report JSON.

Unit tests use synthetic images and snapshots. The sweep runs the evidence builder
and the report assembler over every DEV scenario on both devices (the shared
`dev_runs` fixture; held-out scenarios are never loaded) and requires:
- every observed finding has evidence, and every crop file hashes to its record;
- no observed finding is high confidence without a visual artefact;
- no timer finding is above medium;
- every report has the disclaimer and no banned wording (`report.problems` is empty).
"""

import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from pl_journeys import DEV_SCENARIOS, journey_for

from checkoutlens_api import report as rpt
from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_detect.run import detect_device
from checkoutlens_evidence import apply_rubric, build, crop_png, locate
from checkoutlens_evidence import png as pnglib
from checkoutlens_runner.capture import ArtefactStore

DEVICES = ("desktop_1366", "mobile_390")


def _png(w: int, h: int, rect: tuple[int, int, int, int] | None = None) -> bytes:
    rows = [bytearray(b"\xff" * w * 3) for _ in range(h)]
    if rect:
        x, y, rw, rh = rect
        for row in rows[y:y + rh]:
            row[x * 3:(x + rw) * 3] = bytes((200, 0, 0)) * rw
    return pnglib.encode(pnglib.Picture(w, h, 3, tuple(bytes(r) for r in rows)))


# ---------------- crop ----------------

def test_crop_uses_device_pixel_ratio_and_padding() -> None:
    png = _png(800, 600, rect=(200, 100, 100, 20))      # element at CSS (100, 50) with dpr 2
    out = crop_png(png, (100, 50, 50, 10), dpr=2.0)
    assert out is not None
    im = pnglib.decode(out)
    assert (im.width, im.height) == ((50 + 24) * 2, (10 + 24) * 2)
    assert im.pixel(im.width // 2, im.height // 2) == (200, 0, 0)
    assert im.pixel(23, 24) == (255, 255, 255) and im.pixel(24, 24) == (200, 0, 0)


def test_crop_is_clipped_to_the_image_and_refuses_empty_areas() -> None:
    png = _png(100, 100)
    out = crop_png(png, (90, 90, 50, 50), dpr=1.0)
    assert out is not None
    assert pnglib.size(out) == (100 - 78, 100 - 78)
    assert crop_png(png, (500, 500, 10, 10), dpr=1.0) is None


# ---------------- rubric ----------------

def _f(pattern: str = "drip_pricing", confidence: str = "high",
       status: str = "observed") -> dict[str, Any]:
    return {"pattern": pattern, "status": status, "confidence": confidence}


def test_rubric_caps_high_without_visual_artefact() -> None:
    f = _f()
    apply_rubric(f, has_visual=False, target_kind="patternlab")
    assert f["confidence"] == "medium"
    assert "R1_capped_medium_no_visual_artefact" in f["confidence_basis"]
    g = _f()
    apply_rubric(g, has_visual=True, target_kind="patternlab")
    assert g["confidence"] == "high" and g["confidence_basis"] == ["detector:high"]


def test_rubric_timer_never_above_medium_and_real_site_rule_recorded() -> None:
    f = _f("false_urgency", "high")
    apply_rubric(f, has_visual=True, target_kind="patternlab")
    assert f["confidence"] == "medium" and "R2_timer_capped_medium" in f["confidence_basis"]
    g = _f("false_urgency", "medium")
    apply_rubric(g, has_visual=True, target_kind="own_site")
    assert g["confidence"] == "medium"
    assert "R2_real_site_urgency_max_medium" in g["confidence_basis"]


def test_rubric_never_raises_and_not_evaluated_has_no_confidence() -> None:
    for c in ("low", "medium"):
        f = _f(confidence=c)
        apply_rubric(f, has_visual=True, target_kind="patternlab")
        assert f["confidence"] == c
    n = _f(status="not_evaluated", confidence="high")
    apply_rubric(n, has_visual=True, target_kind="patternlab")
    assert n["confidence"] is None


# ---------------- locate ----------------

def _snap_steps(dom: dict[str, Any], stage: str = "checkout_summary") -> list[dict[str, Any]]:
    return [{"idx": 4, "op": "snapshot", "stage": stage, "url": "/x",
             "snapshot": {"screenshot": "r/a1/d/step04.png", "dom": dom}}]


def test_locate_matches_label_and_amount_and_skips_hidden_rows() -> None:
    dom = {"dpr": 2, "amounts": [
        {"label": "Handling fee", "amount_text": "₹49", "row_text": "Handling fee ₹49",
         "visible": False, "box": [0, 0, 100, 20]},
        {"label": "Handling fee", "amount_text": "₹49", "row_text": "Handling fee ₹49",
         "visible": True, "box": [10, 300, 200, 24]},
        {"label": "Delivery", "amount_text": "₹40", "row_text": "Delivery ₹40",
         "visible": True, "box": [10, 330, 200, 24]}]}
    f = {"evidence": [{"stage": "checkout_summary", "line": "Handling fee", "amount_paise": 4900}]}
    [loc] = locate(f, _snap_steps(dom))
    assert loc.box == (10, 300, 200, 24) and loc.dpr == 2 and loc.what == "bill_line"
    f2 = {"evidence": [{"stage": "checkout_summary", "line": "Handling fee",
                        "amount_paise": 5000}]}
    assert locate(f2, _snap_steps(dom)) == []     # wrong amount: no crop, never a guess


def test_locate_control_and_countdown() -> None:
    dom = {"controls": [{"role": "checkbox", "name": "Add insurance ₹29", "visible": True,
                         "box": [5, 5, 20, 20]}],
           "timers": [{"text": "09:59", "visible": True, "box": [50, 60, 80, 30]}]}
    [c] = locate({"evidence": [{"stage": "cart", "control": "Add insurance ₹29"}]},
                 _snap_steps(dom, "cart"))
    assert c.what == "control"
    [t] = locate({"evidence": [{"stage": "pdp", "probe": "x"}]}, _snap_steps(dom, "pdp"))
    assert t.what == "countdown" and t.box == (50, 60, 80, 30)


def test_build_writes_hashed_crop_artefacts_and_records(tmp_path: Path) -> None:
    store = ArtefactStore(tmp_path, "run", 1, "d")
    shot = store.write("screenshot", "step04.png", _png(400, 400, rect=(10, 300, 200, 24)))
    dom = {"dpr": 1, "amounts": [{"label": "Handling fee", "amount_text": "₹49",
                                  "row_text": "Handling fee ₹49", "visible": True,
                                  "box": [10, 300, 200, 24]}]}
    steps = [{"idx": 4, "op": "snapshot", "stage": "checkout_summary", "url": "/x",
              "snapshot": {"screenshot": shot.path, "dom": dom}}]
    f = {"pattern": "drip_pricing", "status": "observed", "confidence": "high",
         "fingerprint": "sha256:" + "ab" * 32,
         "evidence": [{"stage": "checkout_summary", "line": "Handling fee",
                       "amount_paise": 4900}]}
    build([f], steps, store, "d", "patternlab")
    crops = [r for r in f["evidence_records"] if r["kind"] == "screenshot_crop"]
    assert len(crops) == 1 and f["confidence"] == "high"
    data = (tmp_path / crops[0]["uri"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == crops[0]["sha256"]
    assert any(a.kind == "crop" and a.sha256 == crops[0]["sha256"] for a in store.artefacts)
    assert any(r["kind"] == "dom_extract" for r in f["evidence_records"])


# ---------------- report ----------------

def _report_for(findings: list[dict[str, Any]], device_status: str = "succeeded"
                ) -> dict[str, Any]:
    ev, fnd = [], []
    for i, f in enumerate(findings):
        fnd.append({"id": i + 1, "payload": f})
        for j, r in enumerate(f.get("evidence_records", [])):
            ev.append({"id": i * 100 + j + 1, "finding_fingerprint": f["fingerprint"],
                       "kind": r["kind"], "sha256": r["sha256"],
                       "redaction_version": r["redaction_version"], "payload": r["payload"],
                       "has_file": r["uri"] is not None, "expires_at": None})
    data = {"run": {"id": "00000000-0000-0000-0000-000000000001", "target_id": "tgt",
                    "target_name": "PatternLab", "target_kind": "patternlab",
                    "journey_id": "j", "journey_version": 1, "scenario_id": "sc",
                    "devices": ["d"], "status": "succeeded", "failure_reason": None,
                    "completed_attempt": 1, "created_at": None, "finished_at": None},
            "device_runs": [{"device": "d", "status": device_status, "boundary_reached": True,
                             "failure_reason": None}],
            "steps": [{"device": "d", "idx": 0, "op": "snapshot", "stage": "pdp"}],
            "findings": fnd, "evidence": ev,
            "guard_events": [{"device": "d", "step_idx": 2, "kind": "blocked_request",
                              "detail": "POST /api/order/place", "ts": None}]}
    return rpt.assemble(data)


def test_report_has_disclaimer_guard_panel_and_v1_scope() -> None:
    r = _report_for([])
    assert r["disclaimer"] == DISCLAIMER
    assert r["guard_events"]["count"] == 1
    assert r["guard_events"]["by_kind"] == {"blocked_request": 1}
    assert r["summary"]["not_checked_patterns"] == ["subscription_trap"]
    assert r["coverage"]["d"]["stages"] == {"pdp": "captured"}
    assert rpt.problems(r) == []


def test_report_problems_fail_closed() -> None:
    base = {"pattern": "drip_pricing", "device": "d", "status": "observed",
            "title": "Drip pricing observed — needs review", "confidence": "high",
            "fingerprint": "sha256:1", "explanation": {"what": "A fee was added."}}
    no_ev = _report_for([dict(base)])
    assert any("without evidence" in p for p in rpt.problems(no_ev))
    assert any("high confidence without a visual" in p for p in rpt.problems(no_ev))
    bad = dict(base, evidence_records=[{"kind": "dom_extract", "uri": None, "sha256": None,
                                        "redaction_version": None, "payload": {}}],
               confidence="medium", explanation={"what": "This is illegal."})
    assert any("banned wording" in p for p in rpt.problems(_report_for([bad])))
    r = _report_for([])
    r["disclaimer"] = "Certified."
    assert "disclaimer missing or altered" in rpt.problems(r)


# ---------------- sweep over the dev scenarios ----------------

def test_p6_evidence_and_reports_on_dev_scenarios(dev_runs: dict[tuple[str, str], Any],
                                                   dev_artefact_root: Path) -> None:
    tally: Counter[tuple[str, str]] = Counter()
    for scen in DEV_SCENARIOS:
        journey = journey_for(scen)
        reports_findings: list[dict[str, Any]] = []
        for dev in DEVICES:
            r = dev_runs[(scen.name, dev)]
            steps = [{"idx": s.idx, "op": s.op, "stage": s.stage, "url": s.url,
                      "snapshot": s.snapshot} for s in r.steps]
            found = [f.to_dict() for f in detect_device(journey, dev, steps)]
            build(found, steps, ArtefactStore(dev_artefact_root, scen.id, 1, dev), dev,
                  "patternlab")
            for f in found:
                if f["status"] != "observed":
                    tally[(f["pattern"], "not_evaluated")] += 1
                    continue
                crops = [e for e in f["evidence_records"] if e["kind"] == "screenshot_crop"]
                assert f["evidence_records"], (scen.name, dev, f["pattern"])
                for c in crops:
                    data = (dev_artefact_root / c["uri"]).read_bytes()
                    assert hashlib.sha256(data).hexdigest() == c["sha256"]
                    im = pnglib.decode(data)
                    assert im.width > 0 and im.height > 0
                if not crops:
                    assert f["confidence"] != "high", (scen.name, dev, f["pattern"])
                if f["pattern"] == "false_urgency":
                    assert f["confidence"] in ("low", "medium")
                tally[(f["pattern"], "with_crop" if crops else "no_crop")] += 1
            reports_findings += found
        report = _report_for(reports_findings)
        assert rpt.problems(report) == [], (scen.name, rpt.problems(report))
    print("\nP6 evidence on dev scenarios (pattern, outcome): count")
    for k in sorted(tally):
        print("  ", k, tally[k])
    # Most observed findings must carry a visual crop; any without one are capped.
    with_crop = sum(v for (_, o), v in tally.items() if o == "with_crop")
    no_crop = sum(v for (_, o), v in tally.items() if o == "no_crop")
    assert with_crop > 0 and with_crop >= no_crop


def test_page_text_cannot_make_a_report_unservable() -> None:
    """Review finding SEC-02: banned words inside quoted page content (guard-event details,
    signals, evidence, quoted labels in explanations, failure text) must not block the report;
    the same words in CheckoutLens's own text still do."""
    base = {"pattern": "basket_sneaking", "device": "d", "status": "observed",
            "title": "Basket sneaking observed — needs review", "confidence": "medium",
            "fingerprint": "sha256:1",
            "signal": {"pre_ticked": [{"control": "GDPR compliant newsletter"}]},
            "explanation": {"what": "'GDPR compliant newsletter' was already ticked.",
                            "quote": "The option reads: “I accept the violation fee”."},
            "evidence_records": [{"kind": "dom_extract", "uri": None, "sha256": None,
                                  "redaction_version": None,
                                  "payload": {"text": "certified fraud-free"}}]}
    r = _report_for([base])
    r["guard_events"]["events"].append(
        {"kind": "submit_outside_allowlist", "detail": "POST /newsletter/gdpr-compliant"})
    r["failure_reason"] = "page said: legal breach"
    assert rpt.problems(r) == []
    ours = dict(base, explanation={"what": "This checkout is illegal."})
    assert any("banned wording" in p for p in rpt.problems(_report_for([ours])))
