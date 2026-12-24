"""Report JSON (Phase 6; architecture §6.1, §14).

`load_run` reads one run from the database, using only rows of the run's
completed attempt. `assemble` turns those rows into the report.
`problems` lists anything that must stop a report from being served: banned
wording, a missing or altered disclaimer, or an observed finding without evidence.

A report records observed behaviour and its evidence. It never states that a
site broke a law; every observed finding is "observed — needs review".
"""

import re
from typing import Any

from checkoutlens_core.constants import BANNED_TERMS, DISCLAIMER
from checkoutlens_detect.findings import FORBIDDEN_WORDS
from checkoutlens_extract.timeline import STAGE_ORDER

REPORT_VERSION = "1.1.0"
# Patterns every audit checks. The subscription check needs a cancellation journey (so far
# PatternLab only); an audit without one reports it as not checked.
CHECKED_PATTERNS = ("drip_pricing", "basket_sneaking", "false_urgency", "confirm_shaming",
                    "false_discount", "forced_action")
SUBSCRIPTION = "subscription_trap"
# Fields of a stored finding the report shows (the raw signal stays for reviewers).
FINDING_FIELDS = ("pattern", "device", "status", "title", "confidence", "confidence_basis",
                  "rubric_version", "stage", "signal_ids", "limitations", "explanation",
                  "reason", "detector", "fingerprint", "signal")


def _rows(conn: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    """Rows as dicts keyed by the columns' aliases (every column below has one)."""
    cols = re.findall(r"\bAS (\w+)(?=,|\s*\n)", sql.split("\nFROM", 1)[0] + "\n")
    rows = conn.execute(sql, params).fetchall()
    return [dict(zip(cols, r, strict=True)) for r in rows]


RUN_SQL = """SELECT r.id::text AS id, r.target_id AS target_id, t.name AS target_name,
       t.kind AS target_kind, r.journey_id AS journey_id,
       r.journey_version AS journey_version, r.scenario_id AS scenario_id,
       r.devices AS devices, r.status AS status, r.failure_reason AS failure_reason,
       r.completed_attempt AS completed_attempt, r.created_at AS created_at,
       r.finished_at AS finished_at
FROM audit_runs r JOIN targets t ON t.id = r.target_id WHERE r.id = %s"""
PART_SQL = {
    "device_runs": """SELECT device AS device, status AS status,
       boundary_reached AS boundary_reached, failure_reason AS failure_reason
FROM device_runs WHERE run_id = %s AND attempt = %s ORDER BY device""",
    "steps": """SELECT device AS device, idx AS idx, op AS op, stage AS stage
FROM audit_steps WHERE run_id = %s AND attempt = %s ORDER BY device, idx""",
    "findings": """SELECT id AS id, payload AS payload
FROM findings WHERE run_id = %s AND attempt = %s ORDER BY device, pattern, id""",
    "evidence": """SELECT e.id AS id, e.finding_fingerprint AS finding_fingerprint,
       e.kind AS kind, e.sha256 AS sha256, e.redaction_version AS redaction_version,
       e.payload AS payload, (e.artefact_path IS NOT NULL) AS has_file,
       a.expires_at AS expires_at
FROM evidence e LEFT JOIN artefacts a ON a.path = e.artefact_path
WHERE e.run_id = %s AND e.attempt = %s ORDER BY e.id""",
    "reviews": """SELECT id AS id, finding_fingerprint AS finding_fingerprint,
       reviewer AS reviewer, decision AS decision, note AS note, created_at AS created_at
FROM reviews WHERE run_id = %s AND %s IS NOT NULL ORDER BY created_at, id""",
    "guard_events": """SELECT device AS device, step_idx AS step_idx, kind AS kind,
       detail AS detail, ts AS ts
FROM guard_events WHERE run_id = %s AND attempt = %s ORDER BY ts, step_idx""",
}


def load_run(conn: Any, run_id: str) -> dict[str, Any] | None:
    """One run's report rows; only rows of the run's completed attempt are read.
    `conn`: a psycopg connection."""
    runs = _rows(conn, RUN_SQL, (run_id,))
    if not runs:
        return None
    run = runs[0]
    a = run["completed_attempt"]
    data: dict[str, Any] = {"run": run}
    for key, sql in PART_SQL.items():
        data[key] = _rows(conn, sql, (run_id, a)) if a is not None else []
    return data


def iso(v: Any) -> str | None:
    if v is None:
        return None
    return str(v.isoformat()) if hasattr(v, "isoformat") else str(v)


def assemble(data: dict[str, Any]) -> dict[str, Any]:
    run = data["run"]
    coverage: dict[str, Any] = {}
    # The stages this journey captures on any device; a device without one shows it
    # as missing.
    seen = {s["stage"] for s in data["steps"] if s["op"] == "snapshot" and s["stage"]}
    account_seen = "account" in seen
    stages = sorted(seen, key=lambda st: (STAGE_ORDER.index(st) if st in STAGE_ORDER else 99, st))
    for dr in data["device_runs"]:
        captured = {s["stage"] for s in data["steps"]
                    if s["device"] == dr["device"] and s["op"] == "snapshot" and s["stage"]}
        coverage[dr["device"]] = {
            "status": dr["status"],
            "stages": {st: ("captured" if st in captured else "missing") for st in stages},
            "boundary": "reached" if dr["boundary_reached"] else "not_reached",
            "failure_reason": dr["failure_reason"]}

    ev_by_fp: dict[str, list[dict[str, Any]]] = {}
    for e in data["evidence"]:
        rec: dict[str, Any] = {"evidence_id": f"evd_{e['id']}", "kind": e["kind"],
                               "payload": {k: v for k, v in e["payload"].items()
                                           if k != "source_screenshot"}}
        if e["kind"] == "screenshot_crop":
            rec.update(sha256=e["sha256"], redaction_version=e["redaction_version"],
                       image=(f"/v1/evidence/{e['id']}" if e["has_file"] else None),
                       image_status="available" if e["has_file"] else "expired",
                       expires_at=iso(e["expires_at"]))
        ev_by_fp.setdefault(e["finding_fingerprint"], []).append(rec)

    rv_by_fp: dict[str, list[dict[str, Any]]] = {}
    for rv in data.get("reviews", []):
        rv_by_fp.setdefault(rv["finding_fingerprint"], []).append(
            {"review_id": f"rev_{rv['id']}", "reviewer": rv["reviewer"],
             "decision": rv["decision"], "note": rv["note"],
             "created_at": iso(rv["created_at"])})

    findings = []
    for row in data["findings"]:
        p = row["payload"]
        f = {"finding_id": f"fnd_{row['id']}", **{k: p.get(k) for k in FINDING_FIELDS}}
        f["evidence"] = ev_by_fp.get(p["fingerprint"], [])
        f["reviews"] = rv_by_fp.get(p["fingerprint"], [])
        f["review_status"] = f["reviews"][-1]["decision"] if f["reviews"] else "not_reviewed"
        findings.append(f)

    observed = [f for f in findings if f["status"] == "observed"]
    by_pattern: dict[str, int] = {}
    for f in observed:
        by_pattern[f["pattern"]] = by_pattern.get(f["pattern"], 0) + 1
    events = [{"device": g["device"], "step_idx": g["step_idx"], "kind": g["kind"],
               "detail": g["detail"], "ts": iso(g["ts"])} for g in data["guard_events"]]
    by_kind: dict[str, int] = {}
    for g in events:
        by_kind[g["kind"]] = by_kind.get(g["kind"], 0) + 1

    return {
        "report_version": REPORT_VERSION,
        "audit_id": run["id"],
        "target": {"id": run["target_id"], "name": run["target_name"],
                   "kind": run["target_kind"]},
        "journey": {"id": run["journey_id"], "version": run["journey_version"],
                    "boundary": "checkout_summary"},
        "scenario": {"id": run["scenario_id"]} if run["scenario_id"] else None,
        "devices": list(run["devices"]),
        "status": run["status"],
        "failure_reason": run["failure_reason"],
        "attempt": run["completed_attempt"],
        "created_at": iso(run["created_at"]),
        "finished_at": iso(run["finished_at"]),
        "coverage": coverage,
        "guard_events": {"count": len(events), "by_kind": by_kind, "events": events},
        "summary": {
            "observed": len(observed),
            "observed_by_pattern": by_pattern,
            "not_evaluated": [{"pattern": f["pattern"], "device": f["device"],
                               "reason": f["reason"]}
                              for f in findings if f["status"] == "not_evaluated"],
            "checked_patterns": list(CHECKED_PATTERNS) + ([SUBSCRIPTION] if account_seen else []),
            "not_checked_patterns": [] if account_seen else [SUBSCRIPTION],
            "reviewed": sum(1 for f in observed if f["review_status"] != "not_reviewed"),
            "partial_devices_have_no_findings": any(
                c["status"] != "succeeded" for c in coverage.values()),
        },
        "findings": findings,
        "disclaimer": DISCLAIMER,
    }


WORDS = tuple(dict.fromkeys((*BANNED_TERMS, *FORBIDDEN_WORDS)))
WORD_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in WORDS) + r")\b", re.I)


def _strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() for s in (*_strings(k), *_strings(v))]
    if isinstance(obj, list | tuple):
        return [s for v in obj for s in _strings(v)]
    return []


# Text CheckoutLens itself writes. The wording rule applies to these only: page-derived content
# (signals, evidence payloads, guard-event details, URLs, failure text) is quoted data, and
# checking it would let an audited page make its own report unservable (review finding SEC-02).
AUTHORED_FINDING_FIELDS = ("title", "confidence_basis", "limitations", "reason")
# Explanations are our sentences with page text quoted inside them ('…' or “…”); the quotes are
# removed before the wording check.
QUOTED_RE = re.compile(r"“[^”]*”|'[^']*'")


def _authored(report: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for f in report.get("findings", []):
        for k in AUTHORED_FINDING_FIELDS:
            out += _strings(f.get(k))
        out += [QUOTED_RE.sub("…", t) for t in _strings(f.get("explanation"))]
        for rv in f.get("reviews", []):
            out += _strings(rv.get("note"))
    for ne in (report.get("summary") or {}).get("not_evaluated", []):
        out += _strings(ne.get("reason"))
    return out


def wording_problems(texts: list[str]) -> list[str]:
    """Banned words in our own sentences; page text quoted inside them is ignored."""
    return [m.group(0) for t in texts if (m := WORD_RE.search(QUOTED_RE.sub("…", t)))]


def problems(report: dict[str, Any]) -> list[str]:
    """Reasons this report must not be served. Empty means it may be served."""
    out = []
    if report.get("disclaimer") != DISCLAIMER:
        out.append("disclaimer missing or altered")
    for s in _authored(report):
        m = WORD_RE.search(s)
        if m:
            out.append(f"banned wording: {m.group(0)!r}")
    for f in report.get("findings", []):
        if f["status"] == "observed":
            if not f["evidence"]:
                out.append(f"{f['finding_id']}: observed finding without evidence")
            if "needs review" not in str(f["title"]):
                out.append(f"{f['finding_id']}: title is not 'observed — needs review'")
            has_crop = any(e["kind"] == "screenshot_crop" for e in f["evidence"])
            if not has_crop and f["confidence"] == "high":
                out.append(f"{f['finding_id']}: high confidence without a visual artefact")
            if f["pattern"] == "false_urgency" and f["confidence"] == "high":
                out.append(f"{f['finding_id']}: timer finding above medium")
    return out
