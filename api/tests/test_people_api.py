"""Accounts, ownership, pasted bills and the admin page, against a real Postgres. Google is a
stand-in that answers the token request; every check on its answer is the real code."""

import base64
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from test_p6_api import AUTH, DSN, TOKEN, seeded  # noqa: F401

psycopg = pytest.importorskip("psycopg")
from fastapi.testclient import TestClient  # noqa: E402

from checkoutlens_api.accounts import (  # noqa: E402
    SESSION_COOKIE,
    Settings,
    SignInRefused,
    exchange,
)
from checkoutlens_api.app import create_app  # noqa: E402
from checkoutlens_worker import retention  # noqa: E402
from checkoutlens_worker.patternlab_journeys import DEV_SCENARIOS  # noqa: E402

BASE = "http://127.0.0.1:8080"
OURS = {"X-CL-Request": "1"}
CFG = Settings(BASE, "client-1", "secret-1", frozenset({"boss@example.com"}),
               frozenset({"asha@example.com", "ravi@example.com"}))
BILL = {"shop": "Grocery app", "total_paise": 28800, "first_paise": 23900, "lines": [
    {"label": "Notebook set", "kind": "item", "paise": 19900},
    {"label": "Delivery", "kind": "delivery", "paise": 4000},
    {"label": "Handling fee", "kind": "fee", "paise": 4900}]}


class Google:
    """Answers the code exchange. `claims` overrides what the ID token says."""

    def __init__(self) -> None:
        self.claims: dict[str, Any] = {}
        self.nonce = ""
        self.forms: list[dict[str, str]] = []

    def __call__(self, form: dict[str, str]) -> dict[str, Any]:
        self.forms.append(form)
        body = {"iss": "https://accounts.google.com", "aud": "client-1", "sub": "g-1",
                "exp": time.time() + 600, "nonce": self.nonce, "email_verified": True,
                "email": "asha@example.com", "name": "Asha", **self.claims}
        return {"id_token": "x." + base64.urlsafe_b64encode(
            json.dumps(body).encode()).decode().rstrip("=") + ".y"}


def _one(sql: str, *args: Any) -> Any:
    with psycopg.connect(DSN, autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchone() if cur.description else None


@pytest.fixture
def google() -> Google:
    return Google()


@pytest.fixture
def app(seeded: dict[str, Any], google: Google) -> Any:  # noqa: F811
    return create_app(DSN, seeded["root"], TOKEN, settings=CFG, swap=google)


def _browser(app: Any) -> TestClient:
    return TestClient(app, base_url=BASE, follow_redirects=False)


def _sign_in(app: Any, google: Google, email: str = "asha@example.com",
             **claims: Any) -> tuple[TestClient, str]:
    c = _browser(app)
    r = c.get("/auth/google/start")
    q = parse_qs(urlsplit(r.headers["location"]).query)
    google.nonce = q["nonce"][0]
    google.claims = {"email": email, "sub": "g-" + email, "name": email.split("@")[0], **claims}
    r = c.get(f"/auth/google/callback?code=abc&state={q['state'][0]}")
    assert r.status_code == 303
    return c, r.headers["location"]


# ---------------- signing in ----------------

def test_google_sign_in_opens_a_session(app: Any, google: Google) -> None:
    c = _browser(app)
    assert c.get("/v1/me").json() == {"user": None, "sign_in": "google"}
    assert c.get("/v1/bills").status_code == 401
    r = c.get("/auth/google/start")
    where = urlsplit(r.headers["location"])
    q = parse_qs(where.query)
    assert where.netloc == "accounts.google.com" and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == [BASE + "/auth/google/callback"] and q["scope"] == [
        "openid email profile"]
    flow = r.headers["set-cookie"]
    assert "HttpOnly" in flow and "SameSite=lax" in flow and "Path=/auth/google" in flow
    c, where_to = _sign_in(app, google)
    assert where_to == "/ui/#/check"
    assert c.get("/v1/me").json()["user"] == {"name": "asha", "email": "asha@example.com",
                                              "admin": False}
    assert google.forms[-1]["client_secret"] == "secret-1" and google.forms[-1]["code_verifier"]
    cookie = c.cookies[SESSION_COOKIE]
    stored = _one("SELECT token_hash FROM sessions")[0]
    assert cookie not in stored and len(stored) == 64
    assert c.delete("/v1/session", headers=OURS).status_code == 200
    assert _one("SELECT count(*) FROM sessions") == (0,)


@pytest.mark.parametrize("claims,problem", [
    ({"nonce": "other"}, "bad_answer"), ({"aud": "someone-else"}, "bad_answer"),
    ({"iss": "https://evil.example"}, "bad_answer"), ({"exp": 1}, "bad_answer"),
    ({"sub": ""}, "bad_answer"), ({"email_verified": False}, "email_not_verified"),
    ({"email": "stranger@example.com"}, "not_invited")])
def test_a_wrong_answer_from_google_never_signs_in(app: Any, google: Google,
                                                   claims: dict[str, Any], problem: str) -> None:
    c, where = _sign_in(app, google, **{"email": "asha@example.com", **claims})
    assert where == f"/ui/#/sign-in?problem={problem}"
    assert SESSION_COOKIE not in c.cookies and _one("SELECT count(*) FROM users") == (0,)


def test_the_callback_needs_the_cookie_from_the_same_browser(app: Any, google: Google) -> None:
    a, b = _browser(app), _browser(app)
    state = parse_qs(urlsplit(a.get("/auth/google/start").headers["location"]).query)["state"][0]
    for path in (f"?code=abc&state={state}", "?code=abc&state=", "?code=abc", "?error=denied"):
        where = b.get("/auth/google/callback" + path).headers["location"]
        assert "problem=" in where, path
    assert not google.forms, "no code may be exchanged without the matching cookie"


def test_failed_google_sign_ins_are_throttled(seeded: dict[str, Any],  # noqa: F811
                                              google: Google) -> None:
    """Anyone can start a sign-in, and each callback makes us call Google. Made-up codes must not
    be a way to keep us busy; the wait does not touch the setup key's own counter."""
    app = create_app(DSN, seeded["root"], TOKEN, max_failed_auth=3, settings=CFG, swap=google)
    for _ in range(3):
        assert _sign_in(app, google, aud="someone-else")[1].endswith("=bad_answer")
    asked = len(google.forms)
    assert _sign_in(app, google)[1].endswith("=too_many")
    assert len(google.forms) == asked, "Google is not asked again while waiting"
    assert _browser(app).get("/v1/audits", headers={"Authorization": "Bearer no"}
                             ).status_code == 401


def test_the_code_is_exchanged_through_the_sign_in_proxy_when_there_is_one(
        monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[bytes] = []
    with socket.create_server(("127.0.0.1", 0)) as srv:
        def answer() -> None:
            conn, _ = srv.accept()
            with conn:
                asked.append(conn.recv(4096))
                conn.sendall(b"HTTP/1.1 407 Refused\r\nContent-Length: 0\r\n\r\n")
        t = threading.Thread(target=answer, daemon=True)
        t.start()
        monkeypatch.setenv("CL_SIGNIN_PROXY", f"http://127.0.0.1:{srv.getsockname()[1]}")
        with pytest.raises(SignInRefused, match="google_unreachable"):
            exchange({"code": "one-time-code"})
        t.join(5)
    assert asked[0].startswith(b"CONNECT oauth2.googleapis.com:443 ")
    assert b"one-time-code" not in asked[0], "the proxy only ever sees an encrypted tunnel"


def test_starting_on_another_address_moves_to_the_configured_one(app: Any) -> None:
    c = TestClient(app, base_url="http://localhost:8080", follow_redirects=False)
    r = c.get("/auth/google/start")
    assert r.headers["location"] == BASE + "/auth/google/start" and "set-cookie" not in r.headers


def test_the_setup_key_opens_the_local_owner_only_until_google_is_set_up(
        seeded: dict[str, Any], app: Any, google: Google) -> None:  # noqa: F811
    local = _browser(create_app(DSN, seeded["root"], TOKEN, settings=Settings()))
    assert local.get("/v1/me").json()["sign_in"] == "key"
    assert local.post("/v1/session", json={"key": "nope"}).status_code == 401
    r = local.post("/v1/session", json={"key": TOKEN})
    assert r.status_code == 200 and "SameSite=strict" in r.headers["set-cookie"]
    assert "HttpOnly" in r.headers["set-cookie"]
    bill = local.post("/v1/bills", json=BILL, headers=OURS).json()["bill_id"]
    # Google is now configured: the key and the old session stop working.
    c = _browser(app)
    assert c.post("/v1/session", json={"key": TOKEN}).status_code == 403
    c.cookies.set(SESSION_COOKIE, local.cookies[SESSION_COOKIE])
    assert c.get("/v1/bills").status_code == 401
    # An invited person does not get the owner's bills; the first admin does.
    asha, _ = _sign_in(app, google)
    assert asha.get(f"/v1/bills/{bill}").status_code == 404
    boss, _ = _sign_in(app, google, "boss@example.com")
    assert boss.get(f"/v1/bills/{bill}").status_code == 200


def test_half_configured_sign_in_stops_start_up() -> None:
    for bad in (Settings(client_id="x"), Settings(client_id="x", client_secret="y"),
                Settings(public_url="http://shop.example"), Settings(public_url="ftp://x")):
        with pytest.raises(RuntimeError):
            bad.check()


def test_taking_someone_off_the_list_works_at_once(
        seeded: dict[str, Any], app: Any, google: Google) -> None:  # noqa: F811
    c, _ = _sign_in(app, google)
    fewer = Settings(BASE, "client-1", "secret-1", CFG.admins, frozenset())
    later = _browser(create_app(DSN, seeded["root"], TOKEN, settings=fewer, swap=google))
    later.cookies.set(SESSION_COOKIE, c.cookies[SESSION_COOKIE])
    assert c.get("/v1/bills").status_code == 200 and later.get("/v1/bills").status_code == 401


def test_changes_need_our_own_page(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)
    assert c.post("/v1/bills", json=BILL).status_code == 403
    assert c.post("/v1/bills", json=BILL,
                  headers={**OURS, "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/v1/bills", json=BILL, headers={**OURS, "Origin": BASE}).status_code == 201


# ---------------- pages read with the Chrome button ----------------

def _row(label: str, amount: str, section: str = "Bill") -> dict[str, Any]:
    return {"amount_text": amount, "label": label, "row_text": f"{label} {amount}",
            "section": section, "struck": False, "has_control": False}


def test_pages_from_the_chrome_button_become_a_bill(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)
    box = {"role": "checkbox", "name": "Order protection ₹29", "section": "Extras",
           "checked": True, "disabled": False, "required": False}
    pages = [{"heading": "Bell", "amounts": [_row("", "₹499", "Bell")]},
             {"heading": "Summary", "controls": [box], "amounts": [
                 _row("Bell × 1", "₹499"), _row("Order protection", "₹29"),
                 _row("Total", "₹528")]}]
    assert _browser(app).post("/v1/pages/read", json={"pages": pages}).status_code == 401
    assert c.post("/v1/pages/read", json={"pages": pages}).status_code == 403   # no own-page header
    got = c.post("/v1/pages/read", json={"pages": pages}, headers=OURS).json()
    assert got["first_paise"] == 49900 and got["total_paise"] == 52800
    assert c.get("/v1/bills").json()["bills"] == [], "reading stores nothing"
    body = {"shop": "shop.example", "lines": got["lines"], "total_paise": got["total_paise"],
            "first_paise": got["first_paise"], "pages": pages}
    bid = c.post("/v1/bills", json=body, headers=OURS).json()["bill_id"]
    bill = c.get(f"/v1/bills/{bid}").json()
    assert bill["pages_read"] == 2 and bill["added_paise"] == 2900
    assert [n["pattern"] for n in bill["noticed"]] == ["basket_sneaking"]
    plain = c.post("/v1/bills", json=BILL, headers=OURS).json()["bill_id"]
    assert c.get(f"/v1/bills/{plain}").json()["noticed"] == []
    link = [{**pages[0], "url": "http://x"}]
    assert c.post("/v1/pages/read", json={"pages": link}, headers=OURS).status_code == 422
    many = [pages[0]] * 9
    assert c.post("/v1/pages/read", json={"pages": many}, headers=OURS).status_code == 422
    assert c.post("/v1/pages/read", json={"pages": []}, headers=OURS).status_code == 422


@pytest.mark.parametrize("odd", ["\x00", "\u202e", "\ud800", "\x1b[31m"])
def test_hidden_characters_never_stop_a_bill_being_saved(app: Any, google: Google,
                                                         odd: str) -> None:
    c, _ = _sign_in(app, google)
    lines = [{**BILL["lines"][0], "label": f"Be{odd}ll"}, *BILL["lines"][1:]]
    r = c.post("/v1/bills", content=json.dumps({**BILL, "shop": f"Sh{odd}op", "lines": lines}),
               headers={**OURS, "Content-Type": "application/json"})
    assert r.status_code in (201, 422), r.status_code
    if r.status_code == 201:
        assert odd not in json.dumps(c.get("/v1/bills").json(), ensure_ascii=False)
    r = c.post("/v1/bills/read", content=json.dumps({"text": f"Be{odd}ll ₹5\nTotal ₹5"}),
               headers={**OURS, "Content-Type": "application/json"})
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        assert [x["paise"] for x in r.json()["lines"]] == [500]


# ---------------- whose is it ----------------

def test_people_see_only_their_own_checks(app: Any, google: Google,
                                          seeded: dict[str, Any]) -> None:  # noqa: F811
    asha, _ = _sign_in(app, google)
    ravi, _ = _sign_in(app, google, "ravi@example.com")
    boss, _ = _sign_in(app, google, "boss@example.com")
    bill = asha.post("/v1/bills", json=BILL, headers=OURS).json()["bill_id"]
    body = {"target_id": "tgt_pl", "scenario_id": DEV_SCENARIOS[0].id}
    key = {**OURS, "Idempotency-Key": "same-key-for-both"}
    demo = asha.post("/v1/audits", json=body, headers=key).json()["audit_id"]
    other = ravi.post("/v1/audits", json=body, headers=key).json()["audit_id"]
    assert demo != other, "two people using the same key must not share a check"
    assert [a["audit_id"] for a in asha.get("/v1/audits").json()["audits"]] == [demo]
    assert [b["bill_id"] for b in asha.get("/v1/bills").json()["bills"]] == [bill]
    assert ravi.get("/v1/bills").json()["bills"] == []
    for c in (ravi, boss):                      # an admin can't open someone's bill either
        assert c.get(f"/v1/bills/{bill}").status_code == 404
        assert c.delete(f"/v1/bills/{bill}", headers=OURS).status_code == 404
        assert c.post(f"/v1/bills/{bill}/verdict", json={"verdict": "wrong"},
                      headers=OURS).status_code == 404
    for path in ("", "/report", "/story", "/guard-events"):
        assert ravi.get(f"/v1/audits/{demo}{path}").status_code == 404, path
        assert asha.get(f"/v1/audits/{seeded['run_id']}{path}").status_code == 404, path
    for path in (f"/v1/evidence/{seeded['crop_id']}", f"/v1/pages/{seeded['page_id']}"):
        assert asha.get(path).status_code == 404 and boss.get(path).status_code == 200, path
    fid = _one("SELECT id FROM findings")[0]
    assert asha.post(f"/v1/findings/{fid}/reviews", json={"decision": "agree_observed"},
                     headers=OURS).status_code == 404
    assert boss.get("/v1/audits").json()["audits"] == []
    assert len(boss.get("/v1/audits?everyone=1").json()["audits"]) == 3
    assert len(ravi.get("/v1/audits?everyone=1").json()["audits"]) == 1


def test_the_admin_page_shows_people_and_problems_but_never_a_bill(app: Any,
                                                                   google: Google) -> None:
    asha, _ = _sign_in(app, google)
    boss, _ = _sign_in(app, google, "boss@example.com")
    bill = asha.post("/v1/bills", json=BILL, headers=OURS).json()["bill_id"]
    asha.post(f"/v1/bills/{bill}/verdict", headers=OURS, json={
        "verdict": "wrong", "note": "Mail me at asha@example.com, delivery was free"})
    assert asha.get("/v1/admin/overview").status_code == 403
    assert asha.get("/metrics").status_code == 403
    out = boss.get("/v1/admin/overview")
    d = out.json()
    assert {p["email"]: p["bills"] for p in d["people"]} == {"asha@example.com": 1,
                                                             "boss@example.com": 0}
    assert d["week"]["bills"] == 1
    assert "delivery was free" in d["reports"][0]["note"]
    assert "asha@" not in d["reports"][0]["note"], "contact details are removed from notes"
    for secret in ("Grocery", "Notebook", "28800", "₹288", bill):
        assert secret not in out.text, secret
    who = next(p for p in d["people"] if p["email"] == "asha@example.com")["user_id"]
    me = next(p for p in d["people"] if p["you"])["user_id"]
    path = "/v1/admin/users/{}/access"
    assert boss.post(path.format(me), json={"active": False}, headers=OURS).status_code == 409
    assert asha.post(path.format(me), json={"active": False}, headers=OURS).status_code == 403
    assert boss.post(path.format(who), json={"active": False}, headers=OURS).status_code == 200
    assert asha.get("/v1/bills").status_code == 401
    assert "switched_off" in _sign_in(app, google)[1]
    assert boss.post(path.format(who), json={"active": True}, headers=OURS).status_code == 200
    assert _sign_in(app, google)[1] == "/ui/#/check"


def test_a_script_key_has_no_bills(app: Any) -> None:
    c = _browser(app)
    assert c.get("/v1/bills", headers=AUTH).status_code == 403
    assert c.get("/v1/audits", headers=AUTH).status_code == 200


# ---------------- bills ----------------

def test_a_bill_is_read_checked_kept_and_deleted(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)
    got = c.post("/v1/bills/read", headers=OURS, json={
        "text": "Notebook set ₹199\nDelivery ₹40\nHandling fee ₹49\nTotal ₹288\n"
                "Deliver to: Asha Verma, 12 MG Road, Bengaluru 560001"}).json()
    assert got["total_paise"] == 28800 and [x["paise"] for x in got["lines"]] == [19900, 4000, 4900]
    assert _one("SELECT count(*) FROM bill_checks") == (0,), "reading stores nothing"
    bid = c.post("/v1/bills", headers=OURS, json=BILL).json()["bill_id"]
    r = c.get(f"/v1/bills/{bid}").json()
    assert r["headline"] == "₹49 was added after you started" and r["adds_up"]
    assert [x["label"] for x in r["lines"] if x["marked"]] == ["Handling fee"]
    row = c.get("/v1/bills").json()["bills"][0]
    assert row["added_paise"] == 4900 and row["added"] == ["Handling fee"]
    c.post(f"/v1/bills/{bid}/verdict", headers=OURS, json={"verdict": "right"})
    assert c.get("/v1/accuracy/bills").json() == {"right": 1, "wrong": 0}
    assert c.delete(f"/v1/bills/{bid}", headers=OURS).json() == {"deleted": 1}
    assert _one("SELECT count(*) FROM bill_checks") == (0,)


def test_personal_details_in_labels_are_not_kept(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)
    phone = "98" + "76543210"
    body = {**BILL, "shop": f"Shop {phone}", "lines": [
        {"label": f"Gift for asha@example.com {phone}", "kind": "item", "paise": 28800}]}
    c.post("/v1/bills", headers=OURS, json=body)
    kept = str(_one("SELECT shop, result FROM bill_checks"))
    assert phone not in kept and "asha@" not in kept and "Gift for" in kept


def test_a_cart_link_is_named_not_opened(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)
    got = c.post("/v1/bills/read", headers=OURS,
                 json={"text": "https://www.shop.example/cart?user=1"}).json()
    assert got == {"link": "shop.example", "lines": [], "total_paise": None}


def test_expired_bills_and_sessions_disappear(app: Any, google: Google, tmp_path: Path) -> None:
    c, _ = _sign_in(app, google)
    bid = c.post("/v1/bills", headers=OURS, json=BILL).json()["bill_id"]
    _one("UPDATE bill_checks SET expires_at = now() - interval '1 second'")
    assert c.get(f"/v1/bills/{bid}").status_code == 404
    assert c.get("/v1/bills").json()["bills"] == []
    _one("UPDATE sessions SET expires_at = now() - interval '1 second'")
    assert c.get("/v1/bills").status_code == 401
    with psycopg.connect(DSN) as conn:
        assert retention.expire_accounts_data(conn) == (1, 1)


@pytest.mark.parametrize("body", [
    {**BILL, "lines": []}, {**BILL, "total_paise": -1}, {**BILL, "url": "https://x"},
    {**BILL, "lines": [{"label": "x", "kind": "bribe", "paise": 1}]},
    {**BILL, "lines": BILL["lines"] * 30}])
def test_bad_bills_are_refused(app: Any, google: Google, body: dict[str, Any]) -> None:
    c, _ = _sign_in(app, google)
    assert c.post("/v1/bills", headers=OURS, json=body).status_code == 422


def test_the_message_try_out_uses_the_measured_rules(app: Any, google: Google) -> None:
    c, _ = _sign_in(app, google)

    def ask(text: str) -> dict[str, Any]:
        return c.post("/v1/accuracy/message", headers=OURS, json={"text": text}).json()
    assert ask("No thanks, I don't want to save money")["shaming"]
    assert ask("Hurry! Offer ends in 09:59")["countdown"]
    assert ask("Free returns within 10 days") == {"shaming": None, "countdown": False}
