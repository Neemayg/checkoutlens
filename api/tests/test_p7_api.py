"""Phase 7: the API's write routes and the dashboard host.

Mandatory on GitHub Actions (FastAPI + Postgres); skipped in a local workspace
without them. Uses the seeded database from test_p6_api.
"""

import os
import uuid
from typing import Any

import pytest

if os.environ.get("GITHUB_ACTIONS") != "true":
    pytest.importorskip("fastapi")
    pytest.importorskip("psycopg.rows")
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("needs DATABASE_URL", allow_module_level=True)

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_p6_api import AUTH, DSN, client, seeded  # noqa: E402, F401

from checkoutlens_api import app as app_mod  # noqa: E402
from checkoutlens_api.app import UI_CSP  # noqa: E402
from checkoutlens_worker.patternlab_journeys import DEV_SCENARIOS  # noqa: E402
from checkoutlens_worker.scenario_ids import SCENARIO_JOURNEY_ID  # noqa: E402

SCEN = DEV_SCENARIOS[0].id


def _post(client: TestClient, body: dict[str, Any], key: str | None = None) -> Any:
    headers = {**AUTH, "Idempotency-Key": key or uuid.uuid4().hex}
    return client.post("/v1/audits", headers=headers, json=body)


def _one(sql: str, *args: Any) -> Any:
    with psycopg.connect(DSN, autocommit=True) as c:
        return c.execute(sql, args).fetchone()  # type: ignore[arg-type]


# ---------------- starting audits ----------------

def test_start_patternlab_audit_is_queued_and_idempotent(client: TestClient) -> None:
    key = uuid.uuid4().hex
    r = _post(client, {"target_id": "tgt_pl", "scenario_id": SCEN,
                       "devices": ["desktop_1366"]}, key)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    aid = r.json()["audit_id"]
    row = _one("SELECT journey_id, scenario_id, devices FROM audit_runs WHERE id = %s", aid)
    assert row == (SCENARIO_JOURNEY_ID, SCEN, ["desktop_1366"])
    assert _one("SELECT state FROM jobs WHERE run_id = %s", aid) == ("queued",)
    again = _post(client, {"target_id": "tgt_pl", "scenario_id": SCEN,
                           "devices": ["desktop_1366"]}, key)
    assert again.status_code == 202 and again.json()["audit_id"] == aid
    # The new audit's report is readable while queued (no findings yet).
    rep = client.get(f"/v1/audits/{aid}/report", headers=AUTH).json()
    assert rep["status"] == "queued" and rep["findings"] == []


def test_start_audit_defaults_to_both_devices(client: TestClient) -> None:
    r = _post(client, {"target_id": "tgt_pl", "scenario_id": SCEN})
    assert r.status_code == 202
    assert _one("SELECT devices FROM audit_runs WHERE id = %s",
                r.json()["audit_id"]) == (["desktop_1366", "mobile_390"],)


@pytest.mark.parametrize("body,status", [
    ({"target_id": "tgt_none", "scenario_id": SCEN}, 404),
    ({"target_id": "tgt_pl", "scenario_id": "sc-unknown"}, 422),
    ({"target_id": "tgt_pl", "scenario_id": SCEN, "devices": ["tablet"]}, 422),
    ({"target_id": "tgt_pl", "scenario_id": SCEN, "devices": []}, 422),
    ({"target_id": "tgt_pl", "scenario_id": "../../etc"}, 422),
    ({"target_id": "tgt_pl", "scenario_id": SCEN, "base_url": "http://x"}, 422),
])
def test_start_audit_rejects_bad_requests(client: TestClient, body: dict[str, Any],
                                          status: int) -> None:
    before = _one("SELECT count(*) FROM audit_runs")[0]
    assert _post(client, body).status_code == status
    assert _one("SELECT count(*) FROM audit_runs")[0] == before


def test_start_audit_needs_an_idempotency_key_and_the_token(client: TestClient) -> None:
    body = {"target_id": "tgt_pl", "scenario_id": SCEN}
    assert client.post("/v1/audits", headers=AUTH, json=body).status_code == 422
    assert client.post("/v1/audits", headers={**AUTH, "Idempotency-Key": "short"},
                       json=body).status_code == 422
    assert client.post("/v1/audits", headers={"Idempotency-Key": "k" * 16},
                       json=body).status_code == 401


def test_only_enabled_patternlab_targets_can_be_audited(client: TestClient) -> None:
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("""INSERT INTO targets (id, name, kind, base_url, enabled) VALUES
                     ('tgt_off', 'PatternLab off', 'patternlab', 'http://pl', false),
                     ('tgt_3p', 'Some shop', 'third_party_public', 'https://shop.example', false),
                     ('tgt_own', 'Own site', 'own_site', 'https://own.example', true)""")
    for tid in ("tgt_off", "tgt_3p", "tgt_own"):
        assert _post(client, {"target_id": tid, "scenario_id": SCEN}).status_code == 403, tid
    t = {x["id"]: x["can_audit"] for x in client.get("/v1/targets", headers=AUTH).json()["targets"]}
    assert {k: t[k] for k in ("tgt_pl", "tgt_off", "tgt_3p", "tgt_own")} == {
        "tgt_pl": True, "tgt_off": False, "tgt_3p": False, "tgt_own": False}


def test_queue_limit_per_target(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "MAX_QUEUED_PER_TARGET", 2)
    for _ in range(2):
        assert _post(client, {"target_id": "tgt_pl", "scenario_id": SCEN}).status_code == 202
    assert _post(client, {"target_id": "tgt_pl", "scenario_id": SCEN}).status_code == 429


def test_rel11_reusing_a_key_for_a_different_request_is_refused(client: TestClient) -> None:
    key = uuid.uuid4().hex
    first = _post(client, {"target_id": "tgt_pl", "scenario_id": DEV_SCENARIOS[0].id}, key)
    assert first.status_code == 202
    other = _post(client, {"target_id": "tgt_pl", "scenario_id": DEV_SCENARIOS[1].id}, key)
    assert other.status_code == 409
    assert _one("SELECT count(*) FROM audit_runs WHERE idempotency_key = %s",
                f"ui:{key}") == (1,)
    # The same request again is still answered from the first one.
    same = _post(client, {"target_id": "tgt_pl", "scenario_id": DEV_SCENARIOS[0].id}, key)
    assert same.status_code == 202 and same.json()["audit_id"] == first.json()["audit_id"]


def test_rel11_a_retry_of_an_accepted_request_is_not_refused_when_the_queue_is_full(
        client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "MAX_QUEUED_PER_TARGET", 1)
    key = uuid.uuid4().hex
    body = {"target_id": "tgt_pl", "scenario_id": SCEN}
    first = _post(client, body, key)
    assert first.status_code == 202
    assert _post(client, body).status_code == 429          # a new request: the queue is full
    again = _post(client, body, key)                       # the retry of the accepted one
    assert again.status_code == 202 and again.json()["audit_id"] == first.json()["audit_id"]


def test_rel11_concurrent_requests_cannot_pass_the_queue_cap(
        client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(app_mod, "MAX_QUEUED_PER_TARGET", 3)
    body = {"target_id": "tgt_pl", "scenario_id": SCEN}
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(lambda _: _post(client, body).status_code, range(10)))
    assert codes.count(202) == 3 and codes.count(429) == 7, codes


def test_rel09_healthz_and_metrics_survive_a_database_outage(
        client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # Point the API at a closed port: every database call fails fast, like an outage.
    monkeypatch.setattr(app_mod.psycopg, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(psycopg.OperationalError("down")))
    assert client.get("/healthz").status_code == 200
    r = client.get("/metrics", headers=AUTH)
    assert r.status_code == 200
    assert "checkoutlens_db_up 0" in r.text
    assert "checkoutlens_http_requests_total" in r.text, "request counters must survive"
    assert "checkoutlens_jobs{" not in r.text
    assert client.get("/v1/audits", headers=AUTH).status_code == 503


def test_scenario_list_is_dev_only(client: TestClient) -> None:
    got = client.get("/v1/patternlab/scenarios", headers=AUTH).json()["scenarios"]
    assert [s["id"] for s in got] == [s.id for s in DEV_SCENARIOS]
    assert len(got) == 55
    assert all(s["title"] for s in got)
    assert sorted(s["featured"] for s in got if s["featured"] is not None) == list(range(8))


# ---------------- reviews ----------------

def test_review_is_recorded_and_shown_without_changing_the_finding(
        client: TestClient, seeded: dict[str, Any]) -> None:  # noqa: F811
    fid = _one("SELECT id FROM findings WHERE run_id = %s", seeded["run_id"])[0]
    before = client.get(f"/v1/audits/{seeded['run_id']}/report", headers=AUTH).json()
    r = client.post(f"/v1/findings/{fid}/reviews", headers=AUTH,
                    json={"decision": "needs_more_evidence", "note": "Crop is small."})
    assert r.status_code == 201 and r.json()["reviewer"] == "admin"
    r2 = client.post(f"/v1/findings/{fid}/reviews", headers=AUTH,
                     json={"decision": "agree_observed"})
    assert r2.status_code == 201
    after = client.get(f"/v1/audits/{seeded['run_id']}/report", headers=AUTH).json()
    [f] = after["findings"]
    assert [x["decision"] for x in f["reviews"]] == ["needs_more_evidence", "agree_observed"]
    assert f["review_status"] == "agree_observed" and after["summary"]["reviewed"] == 1
    for k in ("confidence", "status", "title", "evidence", "signal_ids"):
        assert f[k] == before["findings"][0][k], k


@pytest.mark.parametrize("body,status", [
    ({"decision": "confirmed"}, 422),
    ({"decision": "agree_observed", "note": "This shop is committing fraud."}, 422),
    ({"decision": "agree_observed", "note": "x" * 2001}, 422),
    ({"decision": "agree_observed", "extra": 1}, 422),
])
def test_bad_reviews_are_refused(client: TestClient, seeded: dict[str, Any],  # noqa: F811
                                 body: dict[str, Any], status: int) -> None:
    fid = _one("SELECT id FROM findings WHERE run_id = %s", seeded["run_id"])[0]
    assert client.post(f"/v1/findings/{fid}/reviews", headers=AUTH,
                       json=body).status_code == status
    assert _one("SELECT count(*) FROM reviews")[0] == 0


def test_review_unknown_finding_and_auth(client: TestClient) -> None:
    body = {"decision": "agree_observed"}
    assert client.post("/v1/findings/999999/reviews", headers=AUTH,
                       json=body).status_code == 404
    assert client.post("/v1/findings/1/reviews", json=body).status_code == 401


# ---------------- dashboard host ----------------

def test_dashboard_is_served_with_its_own_csp(client: TestClient) -> None:
    r = client.get("/ui/")
    assert r.status_code == 200 and "CheckoutLens" in r.text
    assert r.headers["content-security-policy"] == UI_CSP
    assert r.headers["x-frame-options"] == "DENY"
    js = client.get("/ui/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 307 and home.headers["location"] == "/ui/"
    api = client.get("/v1/audits", headers=AUTH)
    assert api.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert client.get("/ui/../checkoutlens_api/app.py").status_code == 404


def test_evaluations_are_returned_per_split(client: TestClient) -> None:
    from psycopg.types.json import Jsonb
    with psycopg.connect(DSN, autocommit=True) as c:
        for split, n in (("dev", 1), ("dev", 2), ("heldout", 3)):
            c.execute("""INSERT INTO eval_runs (split, harness_version, detector_version,
                                                summary, created_at)
                         VALUES (%s, '1.0.0', '1.0.0', %s, now() + %s * interval '1 second')""",
                      (split, Jsonb({"split": split, "scenarios": n}), n))
    r = client.get("/v1/evaluations", headers=AUTH).json()
    assert r["splits"]["dev"]["scenarios"] == 2          # the latest dev run
    assert r["splits"]["heldout"]["scenarios"] == 3
    assert r["splits"]["real_world"] is None
    assert not any(k in r for k in ("overall", "accuracy", "score"))
    assert client.get("/v1/evaluations").status_code == 401
