"""Evidence builder and confidence rubric (Phase 6; architecture §8, Appendix A3).

For every observed finding this module:
1. locates the page element behind it (the bill row, the pre-ticked control, the
   countdown) in the step snapshot the detector named;
2. crops that element out of the step's screenshot. The screenshot was already
   masked at capture (§11), so a crop can never show more than the stored image;
3. stores the crop as an artefact with a SHA-256 hash, expiry and redaction version;
4. attaches evidence records to the finding, and applies the confidence rubric.

Rubric v1 (applied after the detector's own confidence):
- R1 an observed finding without a visual artefact is capped at medium (§8);
- R2 timer findings are never above medium, and on any target other than
  PatternLab that cap is restated as the real-site rule (roadmap Phase 6);
- R3 a "not evaluated" result carries no confidence.
The rubric only lowers confidence; it never raises it.
"""

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from checkoutlens_extract.money import parse_amount

RUBRIC_VERSION = "1.0.0"
CROP_PAD_CSS = 12          # padding around the element, in CSS pixels
MAX_CROP_CSS = (1600, 900)  # a crop never exceeds this; larger boxes are clipped
ORDER = {"low": 0, "medium": 1, "high": 2}


class Store(Protocol):
    root: Path

    def write(self, kind: str, name: str, data: bytes,
              contains_trace: bool = False) -> Any: ...


@dataclass(frozen=True)
class Located:
    stage: str
    step_idx: int
    screenshot: str            # artefact path, relative to the artefact root
    box: tuple[int, int, int, int]
    dpr: float
    text: str
    what: str                  # bill_line | control | item_line | countdown


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _usable(box: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(box, list | tuple) or len(box) != 4:
        return None
    x, y, w, h = (int(v) for v in box)
    return (x, y, w, h) if w > 0 and h > 0 and x >= 0 and y >= 0 else None


def _snaps_at(steps: list[dict[str, Any]], stage: str) -> list[dict[str, Any]]:
    """Snapshots of a stage, latest first (the most settled view of that page)."""
    out = [s for s in steps if s.get("op") == "snapshot" and s.get("stage") == stage
           and s.get("snapshot") and s["snapshot"].get("screenshot")]
    return out[::-1]


def _only(hits: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The single element a finding is about, or None. Two different elements that both fit
    mean the evidence cannot say which one the finding refers to, so no crop is attached
    rather than a verified picture of the wrong thing (review DET-10)."""
    boxes = {tuple(h.get("box") or ()) for h in hits}
    return hits[0] if len(boxes) == 1 else None


def _amount_row(dom: dict[str, Any], label: str | None, paise: int | None,
                contains: str | None = None, struck: bool | None = None) -> dict[str, Any] | None:
    hits: list[dict[str, Any]] = []
    for a in dom.get("amounts", []):
        if not a.get("visible") or _usable(a.get("box")) is None:
            continue
        pr = parse_amount(str(a.get("amount_text", "")))
        if paise is not None and (pr.amount is None or pr.amount.paise != paise):
            continue
        row = _norm(str(a.get("row_text", "")))
        lab = _norm(str(a.get("label", "")))
        if label is not None and _norm(label) not in (lab, row) and _norm(label) not in row:
            continue
        if contains is not None and _norm(contains) not in row:
            continue
        if struck is not None and bool(a.get("struck")) != struck:
            continue
        hits.append(dict(a))
    return _only(hits)


def locate(finding: dict[str, Any], steps: list[dict[str, Any]]) -> list[Located]:
    """The page elements behind a finding's evidence entries, where they are visible."""
    out: list[Located] = []
    for ev in finding.get("evidence", []):
        stage = str(ev.get("stage", ""))
        for s in _snaps_at(steps, stage):
            snap = s["snapshot"]
            dom = snap.get("dom", {})
            hit: dict[str, Any] | None = None
            what = ""
            if "line" in ev:
                hit, what = _amount_row(dom, str(ev["line"]), ev.get("amount_paise")), "bill_line"
            elif "item" in ev:
                hit = _amount_row(dom, None, ev.get("amount_paise"), contains=str(ev["item"]))
                what = "item_line"
            elif "price" in ev:
                hit = _amount_row(dom, None, ev.get("amount_paise"),
                                  struck={"was": True, "now": False}.get(str(ev["price"])))
                what = "price"
            elif "control" in ev:
                what = "control"
                hit = next((c for c in dom.get("controls", [])
                            if c.get("name") == ev["control"] and c.get("visible")
                            and _usable(c.get("box"))), None)
            elif "probe" in ev:
                what = "countdown"
                hit = _only([t for t in dom.get("timers", [])
                             if t.get("visible") and _usable(t.get("box"))])
            if hit is None:
                continue
            box = _usable(hit.get("box"))
            if box is None:
                continue
            text = str(hit.get("row_text") or hit.get("name") or hit.get("text") or "")
            out.append(Located(stage, int(s.get("idx", -1)), str(snap["screenshot"]), box,
                               float(dom.get("dpr") or 1), text[:300], what))
            break
    return out


def crop_png(png: bytes, box: tuple[int, int, int, int], dpr: float) -> bytes | None:
    """The element's area of a full-page screenshot, padded and clipped to the image."""
    with Image.open(io.BytesIO(png)) as im:
        x, y, w, h = box
        w, h = min(w, MAX_CROP_CSS[0]), min(h, MAX_CROP_CSS[1])
        left = max(0, round((x - CROP_PAD_CSS) * dpr))
        top = max(0, round((y - CROP_PAD_CSS) * dpr))
        right = min(im.width, round((x + w + CROP_PAD_CSS) * dpr))
        bottom = min(im.height, round((y + h + CROP_PAD_CSS) * dpr))
        if right - left < 2 or bottom - top < 2:
            return None
        buf = io.BytesIO()
        im.crop((left, top, right, bottom)).save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def apply_rubric(finding: dict[str, Any], has_visual: bool, target_kind: str) -> None:
    finding["rubric_version"] = RUBRIC_VERSION
    if finding.get("status") != "observed":
        finding["confidence"] = None
        finding["confidence_basis"] = ["R3_not_evaluated_has_no_confidence"]
        return
    original = str(finding["confidence"])
    conf = original
    basis = [f"detector:{original}"]
    if not has_visual and ORDER[conf] > ORDER["medium"]:
        conf = "medium"
        basis.append("R1_capped_medium_no_visual_artefact")
    if finding.get("pattern") == "false_urgency" and ORDER[conf] > ORDER["medium"]:
        conf = "medium"
        basis.append("R2_timer_capped_medium")
    if finding.get("pattern") == "false_urgency" and target_kind != "patternlab":
        basis.append("R2_real_site_urgency_max_medium")
    assert ORDER[conf] <= ORDER[original]  # noqa: S101 - the rubric never raises confidence
    finding["confidence"] = conf
    finding["confidence_basis"] = basis


def build(findings: list[dict[str, Any]], steps: list[dict[str, Any]], store: Store,
          device: str, target_kind: str) -> None:
    """Attach evidence records to each finding (in place) and apply the rubric."""
    for f in findings:
        records: list[dict[str, Any]] = []
        has_visual = False
        if f.get("status") == "observed":
            for n, loc in enumerate(locate(f, steps)):
                png_path = store.root / loc.screenshot
                if not png_path.is_file():
                    continue
                data = crop_png(png_path.read_bytes(), loc.box, loc.dpr)
                if data is None:
                    continue
                art = store.write("crop", f"step{loc.step_idx:02d}_crop_"
                                  f"{str(f['fingerprint']).split(':')[-1][:12]}_{n}.png", data)
                has_visual = True
                records.append({
                    "kind": "screenshot_crop", "uri": art.path, "sha256": art.sha256,
                    "redaction_version": art.redaction_version,
                    "payload": {"stage": loc.stage, "step_idx": loc.step_idx, "device": device,
                                "what": loc.what, "bbox": dict(zip("xywh", loc.box,
                                                                   strict=True)),
                                "text": loc.text, "source_screenshot": loc.screenshot}})
            for ev in f.get("evidence", []):
                records.append({"kind": "dom_extract", "uri": None, "sha256": None,
                                "redaction_version": None,
                                "payload": {**ev, "device": device}})
            if f.get("pattern") == "false_urgency":
                probe = (f.get("signal") or {}).get("probe")
                if probe:
                    records.append({"kind": "timer_probe", "uri": None, "sha256": None,
                                    "redaction_version": None,
                                    "payload": {"device": device, "probe": probe}})
        f["evidence_records"] = records
        apply_rubric(f, has_visual, target_kind)
