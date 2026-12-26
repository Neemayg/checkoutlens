"""Phase 6: the read-only report API.

These tests need FastAPI and a real Postgres. On GitHub Actions they are
mandatory (a missing dependency fails the run); in a local workspace without
them they are skipped.
"""

import hashlib
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

if os.environ.get("GITHUB_ACTIONS") != "true":
    pytest.importorskip("fastapi")
    pytest.importorskip("psycopg.rows")
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("needs DATABASE_URL", allow_module_level=True)

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from checkoutlens_api.app import SECURITY_HEADERS, create_app  # noqa: E402
from checkoutlens_core.constants import DISCLAIMER  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
DSN = os.environ["DATABASE_URL"]
TOKEN = "test-admin-token-" + "x" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FP = "sha256:" + "ab" * 32


def _finding(**over: Any) -> dict[str, Any]:
    f = {"pattern": "drip_pricing", "device": "desktop_1366", "status": "observed",
         "title": "Drip pricing observed — needs review", "confidence": "high",
         "confidence_basis": ["detector:high"], "rubric_version": "1.0.0",
         "stage": "checkout_summary", "signal_ids": ["D1_late_mandatory_line"],
         "limitations": [], "signal": {"target_ref": "Handling fee"},
         "explanation": {"what": "A ₹49 'Handling fee' was added to the payable total.",
                         "cannot_conclude": "Why the charge was added."},
         "reason": None, "detector": {"name": "drip_pricing", "version": "1.0.0"},
         "fingerprint": FP, "evidence": []}
    f.update(over)
    return f


@pytest.fixture
def seeded(tmp_path: Path) -> Iterator[dict[str, Any]]:
    run_id = str(uuid.uuid4())
    crop = b"\x89PNG\r\n\x1a\n" + os.urandom(64)
    rel = f"{run_id}/a1/desktop_1366/step05_crop_abab_0.png"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_bytes(crop)
    sha = hashlib.sha256(crop).hexdigest()
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for f in sorted(MIGRATIONS.glob("*.up.sql")):
            c.execute(f.read_text())  # type: ignore[arg-type]
        c.execute("""INSERT INTO targets (id, name, kind, base_url, enabled)
                     VALUES ('tgt_pl', 'PatternLab', 'patternlab', 'http://patternlab', true)""")
        c.execute("""INSERT INTO audit_runs (id, target_id, journey_id, journey_version,
                         scenario_id, devices, status, current_attempt, completed_attempt,
                         idempotency_key, finished_at)
                     VALUES (%s, 'tgt_pl', 'pl-basic', 1, 'sc-1', ARRAY['desktop_1366'],
                             'succeeded', 1, 1, %s, now())""", (run_id, uuid.uuid4().hex))
        c.execute("""INSERT INTO device_runs (run_id, attempt, device, status, boundary_reached)
                     VALUES (%s, 1, 'desktop_1366', 'succeeded', true)""", (run_id,))
        for idx, stage in ((1, "pdp"), (5, "checkout_summary")):
            c.execute("""INSERT INTO audit_steps (run_id, attempt, device, idx, op, stage,
                                                  redacted_url, ts)
                         VALUES (%s, 1, 'desktop_1366', %s, 'snapshot', %s, '/x', now())""",
                      (run_id, idx, stage))
        c.execute("""INSERT INTO findings (run_id, attempt, fingerprint, pattern, device, stage,
                                           payload)
                     VALUES (%s, 1, %s, 'drip_pricing', 'desktop_1366', 'checkout_summary', %s)""",
                  (run_id, FP, Jsonb(_finding())))
        c.execute("""INSERT INTO artefacts (run_id, attempt, device, kind, path, sha256, bytes,
                                            redaction_version, expires_at)
                     VALUES (%s, 1, 'desktop_1366', 'crop', %s, %s, %s, 'r1',
                             now() + interval '1 day')""", (run_id, rel, sha, len(crop)))
        # A whole-page picture and the page record it belongs to.
        shot = f"{run_id}/a1/desktop_1366/step05.png"
        (tmp_path / shot).write_bytes(crop)
        page_id = c.execute(
            """INSERT INTO artefacts (run_id, attempt, device, kind, path, sha256, bytes,
                                      redaction_version, expires_at)
               VALUES (%s, 1, 'desktop_1366', 'screenshot', %s, %s, %s, 'r1',
                       now() + interval '1 day') RETURNING id""",
            (run_id, shot, sha, len(crop))).fetchone()
        rows = [("Pen × 1", "₹199"), ("Handling fee", "₹49"), ("Total payable", "₹248")]
        dom = {"dpr": 1, "amounts": [
            {"label": lab, "amount_text": amt, "row_text": f"{lab} {amt}", "visible": True,
             "struck": False, "section": "Items", "box": [10, 100 + 20 * i, 200, 20]}
            for i, (lab, amt) in enumerate(rows)]}
        c.execute("UPDATE audit_steps SET record = %s WHERE run_id = %s AND idx = 5",
                  (Jsonb({"screenshot": shot, "dom": dom}), run_id))
        crop_id = c.execute(
            """INSERT INTO evidence (run_id, attempt, finding_fingerprint, kind, artefact_path,
                                     sha256, redaction_version, payload)
               VALUES (%s, 1, %s, 'screenshot_crop', %s, %s, 'r1', %s) RETURNING id""",
            (run_id, FP, rel, sha, Jsonb({"stage": "checkout_summary", "what": "bill_line",
                                          "text": "Handling fee ₹49",
                                          "source_screenshot": "x/step05.png"}))).fetchone()
        dom_id = c.execute(
            """INSERT INTO evidence (run_id, attempt, finding_fingerprint, kind, payload)
               VALUES (%s, 1, %s, 'dom_extract', %s) RETURNING id""",
            (run_id, FP, Jsonb({"stage": "checkout_summary", "line": "Handling fee"}))
        ).fetchone()
        c.execute("""INSERT INTO guard_events (run_id, attempt, device, step_idx, kind, detail)
                     VALUES (%s, 1, 'desktop_1366', 3, 'blocked_request',
                             'POST /api/order/place')""", (run_id,))
    yield {"run_id": run_id, "root": tmp_path, "rel": rel, "sha": sha, "crop": crop,
           "crop_id": crop_id[0], "dom_id": dom_id[0], "page_id": page_id[0], "shot": shot}


@pytest.fixture
def client(seeded: dict[str, Any]) -> TestClient:
    return TestClient(create_app(DSN, seeded["root"], TOKEN))


def _sql(sql: str, *args: Any) -> None:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute(sql, args)  # type: ignore[arg-type]


def _one_id(sql: str) -> int:
    with psycopg.connect(DSN, autocommit=True) as c:
        row = c.execute(sql).fetchone()  # type: ignore[arg-type]
        assert row
        return int(row[0])


# ---------------- startup and auth ----------------

def test_app_refuses_to_start_without_a_strong_token(tmp_path: Path) -> None:
    for bad in ("", "short"):
        with pytest.raises(RuntimeError):
            create_app(DSN, tmp_path, bad)
    with pytest.raises(RuntimeError):
        create_app("", tmp_path, TOKEN)


def test_every_v1_route_needs_the_token(seeded: dict[str, Any]) -> None:
    # Room for every wrong attempt below; the limit itself has its own tests.
    client = TestClient(create_app(DSN, seeded["root"], TOKEN, max_failed_auth=100))
    rid = seeded["run_id"]
    paths = ["/v1/audits", f"/v1/audits/{rid}", f"/v1/audits/{rid}/report",
             f"/v1/audits/{rid}/story", f"/v1/pages/{seeded['page_id']}",
             f"/v1/audits/{rid}/guard-events", f"/v1/evidence/{seeded['crop_id']}"]
    for p in paths:
        assert client.get(p).status_code == 401, p
        assert client.get(p, headers={"Authorization": "Bearer wrong"}).status_code == 401, p
        assert client.get(p, headers={"Authorization": TOKEN}).status_code == 401, p
        assert client.get(p, headers=AUTH).status_code == 200, p
    assert client.get("/healthz").status_code == 200


def test_routes_take_ids_not_urls(client: TestClient) -> None:
    routes = {(r.path, m) for r in client.app.routes  # type: ignore[attr-defined]
              for m in getattr(r, "methods", set())}
    # Every write route, listed on purpose: a new one has to be added here. None takes a URL to
    # open: /v1/bills/read is handed text, and only names the shop if that text is a link;
    # /v1/pages/read is handed what the Chrome button saw, and refuses an address.
    assert {(p, m) for p, m in routes if m not in ("GET", "HEAD")} == {
        ("/v1/audits", "POST"), ("/v1/findings/{finding_id}/reviews", "POST"),
        ("/v1/session", "POST"), ("/v1/session", "DELETE"),
        ("/v1/bills/read", "POST"), ("/v1/pages/read", "POST"),
        ("/v1/bills", "POST"), ("/v1/bills", "DELETE"),
        ("/v1/bills/{bill_id}", "DELETE"), ("/v1/bills/{bill_id}/verdict", "POST"),
        ("/v1/accuracy/message", "POST"), ("/v1/admin/users/{user_id}/access", "POST")}
    assert {p for p, _ in routes} == {
        "/", "/healthz", "/readyz", "/metrics", "/v1/audits", "/v1/audits/{audit_id}",
        "/v1/audits/{audit_id}/report",
        "/v1/audits/{audit_id}/story", "/v1/pages/{picture_id}",
        "/v1/audits/{audit_id}/guard-events", "/v1/evidence/{evidence_id}", "/v1/targets",
        "/v1/me", "/v1/session", "/auth/google/start", "/auth/google/callback",
        "/v1/bills/read", "/v1/pages/read",
        "/v1/bills", "/v1/bills/{bill_id}", "/v1/bills/{bill_id}/verdict",
        "/v1/accuracy/message", "/v1/accuracy/bills", "/v1/admin/overview",
        "/v1/admin/users/{user_id}/access", "/v1/patternlab/scenarios",
        "/v1/findings/{finding_id}/reviews", "/v1/evaluations"}
    r = client.post("/v1/audits", headers={**AUTH, "Idempotency-Key": "k" * 16},
                    json={"url": "http://x"})
    assert r.status_code == 422          # unknown fields (like a URL) are refused
    # No interactive docs or schema are exposed.
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(p).status_code == 404


# ---------------- report ----------------

def test_a_review_note_with_a_hidden_character_is_saved(client: TestClient,
                                                        seeded: dict[str, Any]) -> None:
    [f] = client.get(f"/v1/audits/{seeded['run_id']}/report", headers=AUTH).json()["findings"]
    r = client.post(f"/v1/findings/{f['finding_id'].removeprefix('fnd_')}/reviews", headers=AUTH,
                    json={"decision": "agree_observed", "note": "seen\x00 twice"})
    assert r.status_code == 201 and r.json()["note"] == "seen twice", r.text


def test_report_shape_disclaimer_evidence_and_guard_panel(client: TestClient,
                                                          seeded: dict[str, Any]) -> None:
    r = client.get(f"/v1/audits/{seeded['run_id']}/report", headers=AUTH)
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    assert r.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert r.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "camera=()" in r.headers["Permissions-Policy"]
    rep = r.json()
    assert rep["disclaimer"] == DISCLAIMER
    assert rep["coverage"]["desktop_1366"] == {
        "status": "succeeded", "boundary": "reached", "failure_reason": None,
        "stages": {"pdp": "captured", "checkout_summary": "captured"}}
    assert rep["guard_events"]["count"] == 1
    assert rep["guard_events"]["events"][0]["kind"] == "blocked_request"
    [f] = rep["findings"]
    assert f["title"].endswith("observed — needs review")
    kinds = {e["kind"]: e for e in f["evidence"]}
    assert kinds["screenshot_crop"]["image"] == f"/v1/evidence/{seeded['crop_id']}"
    assert kinds["screenshot_crop"]["sha256"] == seeded["sha"]
    assert "source_screenshot" not in kinds["screenshot_crop"]["payload"]
    assert rep["summary"]["observed_by_pattern"] == {"drip_pricing": 1}

    s = client.get(f"/v1/audits/{seeded['run_id']}", headers=AUTH).json()
    assert s["guard_events"] == 1 and s["summary"]["observed"] == 1
    assert s["disclaimer"] == DISCLAIMER and "findings" not in s
    lst = client.get("/v1/audits", headers=AUTH).json()
    assert lst["audits"][0]["observed"] == 1 and lst["disclaimer"] == DISCLAIMER


def test_report_with_banned_wording_is_not_served(client: TestClient,
                                                  seeded: dict[str, Any]) -> None:
    bad = _finding(explanation={"what": "This checkout is illegal."})
    _sql("UPDATE findings SET payload = %s WHERE run_id = %s", Jsonb(bad), seeded["run_id"])
    r = client.get(f"/v1/audits/{seeded['run_id']}/report", headers=AUTH)
    assert r.status_code == 500 and "illegal" not in r.text


def test_observed_finding_without_evidence_is_not_served(client: TestClient,
                                                         seeded: dict[str, Any]) -> None:
    _sql("DELETE FROM evidence WHERE run_id = %s", seeded["run_id"])
    assert client.get(f"/v1/audits/{seeded['run_id']}/report",
                      headers=AUTH).status_code == 500


def test_unknown_or_malformed_audit_ids(client: TestClient) -> None:
    assert client.get(f"/v1/audits/{uuid.uuid4()}/report", headers=AUTH).status_code == 404
    assert client.get("/v1/audits/not-a-uuid/report", headers=AUTH).status_code == 404
    assert client.get("/v1/audits/..%2F..%2Fetc/report", headers=AUTH).status_code == 404


# ---------------- evidence images ----------------

def test_evidence_image_is_served_with_its_hash(client: TestClient,
                                                seeded: dict[str, Any]) -> None:
    r = client.get(f"/v1/evidence/{seeded['crop_id']}", headers=AUTH)
    assert r.status_code == 200 and r.content == seeded["crop"]
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-evidence-sha256"] == seeded["sha"]


def test_tampered_evidence_is_refused(client: TestClient, seeded: dict[str, Any]) -> None:
    (seeded["root"] / seeded["rel"]).write_bytes(b"\x89PNG tampered")
    assert client.get(f"/v1/evidence/{seeded['crop_id']}", headers=AUTH).status_code == 409


def test_expired_evidence_is_refused(client: TestClient, seeded: dict[str, Any]) -> None:
    _sql("UPDATE artefacts SET expires_at = now() - interval '1 second' WHERE path = %s",
         seeded["rel"])
    assert client.get(f"/v1/evidence/{seeded['crop_id']}", headers=AUTH).status_code == 410


def test_evidence_path_outside_the_root_is_refused(client: TestClient,
                                                   seeded: dict[str, Any]) -> None:
    outside = seeded["root"].parent / "outside.png"
    outside.write_bytes(seeded["crop"])
    rel = "../outside.png"
    _sql("""INSERT INTO artefacts (run_id, attempt, device, kind, path, sha256, bytes,
                                   redaction_version, expires_at)
            VALUES (%s, 1, 'desktop_1366', 'crop', %s, %s, 1, 'r1', now() + interval '1 day')""",
         seeded["run_id"], rel, seeded["sha"])
    _sql("UPDATE evidence SET artefact_path = %s WHERE id = %s", rel, seeded["crop_id"])
    assert client.get(f"/v1/evidence/{seeded['crop_id']}", headers=AUTH).status_code == 404


def test_only_crop_evidence_has_an_image(client: TestClient, seeded: dict[str, Any]) -> None:
    assert client.get(f"/v1/evidence/{seeded['dom_id']}", headers=AUTH).status_code == 404
    assert client.get("/v1/evidence/999999", headers=AUTH).status_code == 404
    assert client.get("/v1/evidence/abc", headers=AUTH).status_code == 422


# ---------------- the shopper's story and page pictures ----------------

def test_story_tells_the_bill_in_plain_words(client: TestClient, seeded: dict[str, Any]) -> None:
    _sql("""UPDATE findings SET payload = jsonb_set(payload, '{signal}', %s)""", Jsonb(
        {"late_lines": [{"label": "Handling fee", "amount_paise": 4900, "disclosure": "none",
                         "first_seen_stage": "checkout_summary"}]}))
    s = client.get(f"/v1/audits/{seeded['run_id']}/story", headers=AUTH).json()
    assert s["headline"] == "₹49 of your ₹248 bill was added along the way"
    bill = s["views"]["desktop_1366"]["bill"]
    assert bill["adds_up"] and [(r["label"], r["note"]) for r in bill["rows"]] == [
        ("Pen × 1", None), ("Handling fee", "Not shown earlier")]
    page = s["views"]["desktop_1366"]["pages"][-1]
    assert page["name"] == "Final bill" and page["price"] == "₹248"
    r = client.get(page["image"], headers=AUTH)
    assert r.status_code == 200 and r.content == seeded["crop"]
    assert s["disclaimer"] == DISCLAIMER and "source_screenshot" not in str(s)


def test_story_obeys_the_same_wording_and_evidence_checks(client: TestClient,
                                                          seeded: dict[str, Any]) -> None:
    _sql("DELETE FROM evidence")
    r = client.get(f"/v1/audits/{seeded['run_id']}/story", headers=AUTH)
    assert r.status_code == 500 and "checks" in r.json()["detail"]
    assert client.get("/v1/audits/nope/story", headers=AUTH).status_code == 404


def test_page_pictures_are_refused_when_altered_expired_or_of_another_kind(
        client: TestClient, seeded: dict[str, Any]) -> None:
    url = f"/v1/pages/{seeded['page_id']}"
    other = _one_id("SELECT id FROM artefacts WHERE kind = 'crop'")
    assert client.get(f"/v1/pages/{other}", headers=AUTH).status_code == 404
    (seeded["root"] / seeded["shot"]).write_bytes(b"changed")
    assert client.get(url, headers=AUTH).status_code == 409
    _sql("UPDATE artefacts SET path = '../../etc/hostname' WHERE id = %s", seeded["page_id"])
    assert client.get(url, headers=AUTH).status_code == 404
    _sql("UPDATE artefacts SET expires_at = now() - interval '1 day' WHERE id = %s",
         seeded["page_id"])
    assert client.get(url, headers=AUTH).status_code == 410


def test_story_after_the_page_text_expired_says_so(client: TestClient,
                                                   seeded: dict[str, Any]) -> None:
    _sql("UPDATE audit_steps SET record = '{}'::jsonb")
    s = client.get(f"/v1/audits/{seeded['run_id']}/story", headers=AUTH).json()
    assert s["headline"] == "The page details of this check have been deleted"
    assert s["views"] == {} and len(s["concerns"]) == 1


def test_the_list_does_not_call_an_unreadable_check_clean(client: TestClient,
                                                          seeded: dict[str, Any]) -> None:
    _sql("""UPDATE findings SET payload = payload || '{"status": "not_evaluated"}'""")
    a = client.get("/v1/audits", headers=AUTH).json()["audits"][0]
    assert (a["concerns"], a["unsure"]) == (0, 1)


def test_a_running_audit_reports_where_it_is(client: TestClient, seeded: dict[str, Any]) -> None:
    _sql("""UPDATE audit_runs SET status = 'running', completed_attempt = NULL,
            progress = '{"device": "desktop_1366", "stage": "cart"}'""")
    s = client.get(f"/v1/audits/{seeded['run_id']}/story", headers=AUTH).json()
    assert s["status"] == "running" and s["progress"]["stage"] == "cart"
    assert s["views"] == {} and s["concerns"] == [] and s["clear"] == []


def test_readyz_reports_the_database_and_hides_why(client: TestClient,
                                                   seeded: dict[str, Any]) -> None:
    assert client.get("/readyz").json() == {"status": "ready"}
    down = TestClient(create_app("postgresql://nobody@127.0.0.1:1/none", seeded["root"], TOKEN))
    r = down.get("/readyz")
    assert r.status_code == 503 and r.json() == {"status": "unavailable"}


def test_requests_are_logged_without_secrets_or_ids(client: TestClient,
                                                    seeded: dict[str, Any]) -> None:
    import io
    import logging

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("checkoutlens.api")
    logger.addHandler(handler)
    try:
        rid = seeded["run_id"]
        r = client.get(f"/v1/audits/{rid}?secret=abc", headers=AUTH)
        client.get("/v1/audits", headers={"Authorization": "Bearer wrong-token-value"})
    finally:
        logger.removeHandler(handler)
    out = stream.getvalue()
    assert r.headers["X-Request-ID"] and f"{rid}" not in out
    assert "/v1/audits/{audit_id}" in out and "401" in out
    assert TOKEN.split(" ", 1)[-1] not in out and "wrong-token-value" not in out
    assert "secret=abc" not in out


def test_repeated_failed_sign_ins_are_throttled(seeded: dict[str, Any]) -> None:
    c = TestClient(create_app(DSN, seeded["root"], TOKEN, max_failed_auth=3))
    bad = {"Authorization": "Bearer wrong"}
    assert [c.get("/v1/audits", headers=bad).status_code for _ in range(3)] == [401] * 3
    r = c.get("/v1/audits", headers=bad)
    assert r.status_code == 429 and r.headers["Retry-After"] == "60"
    # Review SEC-10: the right token is never locked out by other clients' wrong guesses.
    assert c.get("/v1/audits", headers=AUTH).status_code == 200
    assert c.get("/healthz").status_code == 200


def test_correct_sign_ins_never_count_as_failures(seeded: dict[str, Any]) -> None:
    c = TestClient(create_app(DSN, seeded["root"], TOKEN, max_failed_auth=2))
    assert all(c.get("/v1/audits", headers=AUTH).status_code == 200 for _ in range(10))


def _fails(c: TestClient, n: int, xff: str | None = None) -> list[int]:
    h = {"Authorization": "Bearer wrong"}
    if xff is not None:
        h["X-Forwarded-For"] = xff
    return [c.get("/v1/audits", headers=h).status_code for _ in range(n)]


def test_spoofed_forwarding_header_does_not_dodge_the_throttle(seeded: dict[str, Any]) -> None:
    # No trusted proxies: the header is ignored, so rotating it buys nothing.
    c = TestClient(create_app(DSN, seeded["root"], TOKEN, max_failed_auth=3),
                   client=("203.0.113.9", 5000))
    codes = [_fails(c, 1, f"9.9.9.{i}")[0] for i in range(5)]
    assert codes == [401, 401, 401, 429, 429]


def test_trusted_proxy_separates_clients_and_ignores_forged_prefixes(
        seeded: dict[str, Any]) -> None:
    c = TestClient(create_app(DSN, seeded["root"], TOKEN, max_failed_auth=2,
                              trusted_proxies="10.0.0.0/8"), client=("10.0.0.5", 5000))
    assert _fails(c, 3, "1.1.1.1, 198.51.100.7") == [401, 401, 429]
    # The attacker rotates the forged part; same real client, still locked out.
    assert _fails(c, 1, "2.2.2.2, 198.51.100.7") == [429]
    # ...and the admin behind that same address still gets in with the right token.
    assert c.get("/v1/audits", headers={**AUTH, "X-Forwarded-For": "198.51.100.7"}
                 ).status_code == 200
    # A different real client behind the same proxy is not affected.
    assert _fails(c, 1, "198.51.100.8") == [401]
    assert c.get("/v1/audits", headers={**AUTH, "X-Forwarded-For": "198.51.100.9"}
                 ).status_code == 200


def test_throttle_memory_is_bounded_and_errors_stay_generic(seeded: dict[str, Any]) -> None:
    c = TestClient(create_app(DSN, seeded["root"], TOKEN, trusted_proxies="10.0.0.0/8"),
                   client=("10.0.0.5", 5000))
    for i in range(1500):
        r = c.get("/v1/audits", headers={"Authorization": "Bearer x",
                                         "X-Forwarded-For": f"20.{i // 250}.{i % 250}.1"})
        assert r.status_code == 401 and r.json() == {"detail": "missing or invalid token"}


def test_metrics_need_the_token_and_expose_counts_without_ids(
        client: TestClient, seeded: dict[str, Any]) -> None:
    assert client.get("/metrics").status_code == 401
    client.get("/v1/audits", headers=AUTH)
    r = client.get("/metrics", headers=AUTH)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert 'checkoutlens_http_requests_total{route="/v1/audits",status="2xx"}' in body
    assert "checkoutlens_jobs{state=" in body and "checkoutlens_audit_runs{status=" in body
    assert "checkoutlens_auth_failures_total" in body
    assert TOKEN not in body
