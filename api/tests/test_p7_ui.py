"""Phase 7: the dashboard, driven in a real browser.

The dashboard's own static files are served behind a small stand-in API (Starlette)
that returns report JSON in the real shape and applies the dashboard's real
Content-Security-Policy, so the browser enforces it. The real FastAPI routes are
covered in test_p6_api.py / test_p7_api.py (with Postgres).

Checks: sign in; the audit list; a report with the stage track, findings,
not-evaluated results, guard events and the disclaimer; the evidence drawer
(image fetched with the token, hash shown); recording a review; starting an
audit; hostile text shown as text; no console errors or CSP violations; no
horizontal overflow on a phone-sized screen.
"""

import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, Page
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import build_accuracy
from checkoutlens_core.constants import DISCLAIMER
from checkoutlens_evidence import png as pnglib

STATIC = Path(__file__).resolve().parents[1] / "checkoutlens_api" / "static"
TOKEN = "ui-test-token-" + "y" * 32
AID = "11111111-2222-3333-4444-555555555555"
NEW_AID = "99999999-2222-3333-4444-555555555555"
HOSTILE = '<img src=x onerror="window.__xss=1">'
UI_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
          "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
          "frame-ancestors 'none'")


def _png() -> bytes:
    return pnglib.encode(pnglib.blank(240, 40, (255, 244, 226)))


PNG = _png()


def _report(status: str = "succeeded") -> dict[str, Any]:
    drip = {"finding_id": "fnd_7", "pattern": "drip_pricing", "device": "desktop_1366",
            "status": "observed", "title": "Drip pricing observed — needs review",
            "confidence": "high", "confidence_basis": ["detector:high"],
            "stage": "checkout_summary", "signal_ids": ["D1_late_mandatory_line"],
            "limitations": [], "reason": None, "fingerprint": "sha256:aa",
            "explanation": {"what": f"A ₹49 'Handling fee' was added. {HOSTILE}",
                            "cannot_conclude": "Why the charge was added."},
            "evidence": [
                {"evidence_id": "evd_1", "kind": "screenshot_crop", "sha256": "ab" * 32,
                 "redaction_version": "r1", "image": "/v1/evidence/1",
                 "image_status": "available", "expires_at": None,
                 "payload": {"stage": "checkout_summary", "device": "desktop_1366",
                             "what": "bill_line", "text": "Handling fee ₹49"}},
                {"evidence_id": "evd_2", "kind": "dom_extract",
                 "payload": {"stage": "checkout_summary", "line": "Handling fee",
                             "amount_paise": 4900}}],
            "reviews": [], "review_status": "not_reviewed"}
    ne = {"finding_id": "fnd_8", "pattern": "false_urgency", "device": "mobile_390",
          "status": "not_evaluated", "title": None, "confidence": None,
          "stage": "pdp", "signal_ids": [], "limitations": [],
          "reason": "clock_does_not_drive_timer", "explanation": None, "evidence": [],
          "reviews": [], "review_status": "not_reviewed", "fingerprint": "sha256:bb"}
    return {
        "report_version": "1.0.0", "audit_id": AID,
        "target": {"id": "tgt_pl", "name": "PatternLab", "kind": "patternlab"},
        "journey": {"id": "pl-dev-scenario", "version": 1, "boundary": "checkout_summary"},
        "scenario": {"id": "sc-4ca176"}, "devices": ["desktop_1366", "mobile_390"],
        "status": status, "attempt": 1,
        "failure_reason": ("mobile_390: guard: blocked_request" if status == "partial" else None),
        "created_at": "2026-12-11T10:00:00+00:00", "finished_at": None,
        "coverage": {
            "desktop_1366": {"status": "succeeded", "boundary": "reached", "failure_reason": None,
                             "stages": {"pdp": "captured", "cart": "captured",
                                        "checkout_address": "captured",
                                        "checkout_summary": "captured"}},
            "mobile_390": {"status": "partial", "boundary": "not_reached",
                           "failure_reason": "guard", "stages": {
                               "pdp": "captured", "cart": "captured",
                               "checkout_address": "missing", "checkout_summary": "missing"}}},
        "guard_events": {"count": 1, "by_kind": {"blocked_request": 1}, "events": [
            {"device": "mobile_390", "step_idx": 6, "kind": "blocked_request",
             "detail": "POST /api/order/place", "ts": None}]},
        "summary": {"observed": 1, "observed_by_pattern": {"drip_pricing": 1},
                    "not_evaluated": [{"pattern": "false_urgency", "device": "mobile_390",
                                       "reason": "clock_does_not_drive_timer"}],
                    "checked_patterns": ["drip_pricing", "basket_sneaking", "false_urgency",
                                         "confirm_shaming", "false_discount", "forced_action"],
                    "not_checked_patterns": ["subscription_trap"],
                    "reviewed": 0, "partial_devices_have_no_findings": True},
        "findings": [drip, ne], "disclaimer": DISCLAIMER}


def _story(status: str = "partial", progress: dict[str, Any] | None = None) -> dict[str, Any]:
    pages = [{"stage": st, "name": n, "price": p, "image": "/v1/pages/1", "marks": m, "dpr": 1.0}
             for st, n, p, m in (("pdp", "Product page", "₹199", []),
                                 ("checkout_summary", "Final bill", "₹248", [[24, 10, 120, 20]]))]
    done = status not in ("queued", "running")
    bill = {"rows": [
        {"label": f"Pen {HOSTILE}", "amount_paise": 19900, "amount": "₹199", "note": None,
         "first_shown": "Product page", "included": False, "folded_away": False},
        {"label": "Handling fee", "amount_paise": 4900, "amount": "₹49",
         "note": "Not shown earlier", "first_shown": "Final bill", "included": False,
         "folded_away": False}], "total_paise": 24800, "total": "₹248", "extra_paise": 4900,
        "extra": "₹49", "adds_up": True, "gap": "₹0"}
    return {"audit_id": AID, "status": status, "title": "A fee that shows up late",
            "devices": ["desktop_1366", "mobile_390"], "shop": "PatternLab", "demo": True,
            "failure_reason": "mobile_390: guard: blocked_request" if done else None,
            "created_at": "2026-12-11T10:00:00+00:00", "finished_at": None,
            "headline": "₹49 of your ₹248 bill was added along the way" if done
            else "Checking the shop now", "subline": "", "progress": progress,
            "concerns": [{"pattern": "drip_pricing", "title": "A charge showed up late",
                          "what": f"“Handling fee” first appeared on the final bill. {HOSTILE}",
                          "advice": "Compare the final total.", "unsure": False,
                          "devices": ["desktop_1366"], "finding_ids": ["fnd_7"]}] if done else [],
            "views": {"desktop_1366": {"bill": bill, "pages": pages},
                      "mobile_390": {"bill": None, "pages": pages}} if done else {},
            "unfinished_devices": [], "clear": ["Extras added for you"] if done else [],
            "unsure": [{"check": "Countdown timers", "why": "The timer could not be moved."}]
            if done else [], "blocked_actions": 1, "disclaimer": DISCLAIMER}


class Stub:
    def __init__(self) -> None:
        self.reviews: list[dict[str, Any]] = []
        self.audits_posted: list[tuple[dict[str, Any], str]] = []
        self.auth_seen: list[str] = []
        self.polls = 0

    def ok(self, request: Request) -> bool:
        a = request.cookies.get("cl_session", "")
        self.auth_seen.append(a)
        return a == "signed-in"

    def app(self) -> Starlette:
        def guard(fn: Any) -> Any:
            async def inner(request: Request) -> Response:
                if not self.ok(request):
                    return JSONResponse({"detail": "missing or invalid token"}, 401)
                return await fn(request)
            return inner

        async def me(request: Request) -> Response:
            user = {"name": "Owner", "email": None, "admin": True} if self.ok(request) else None
            return JSONResponse({"user": user, "sign_in": "key"})

        async def session(request: Request) -> Response:
            if (await request.json())["key"] != TOKEN:
                return JSONResponse({"detail": "missing or invalid token"}, 401)
            r = JSONResponse({"status": "signed in"})
            r.set_cookie("cl_session", "signed-in", httponly=True, samesite="strict")
            return r

        async def bills(request: Request) -> Response:
            return JSONResponse({"bills": [], "kept_days": 30, "disclaimer": DISCLAIMER})

        async def verdicts(request: Request) -> Response:
            return JSONResponse({"right": 0, "wrong": 0})

        async def audits(request: Request) -> Response:
            if request.method == "POST":
                self.audits_posted.append((await request.json(),
                                           request.headers.get("idempotency-key", "")))
                return JSONResponse({"audit_id": NEW_AID, "status": "queued"}, 202)
            return JSONResponse({"disclaimer": DISCLAIMER, "audits": [
                {"audit_id": AID, "target_id": "tgt_pl", "journey_id": "pl-dev-scenario",
                 "scenario_id": f"sc-4ca176{HOSTILE}", "devices": ["desktop_1366", "mobile_390"],
                 "status": "succeeded", "failure_reason": None, "observed": 1,
                 "concerns": 1, "title": f"Late fee {HOSTILE}",
                 "guard_events": 1, "created_at": "2026-12-11T10:00:00+00:00",
                 "finished_at": None}]})

        async def report(request: Request) -> Response:
            aid = request.path_params["aid"]
            r = _report("queued" if aid == NEW_AID else "partial")
            if aid == NEW_AID:
                r.update(audit_id=NEW_AID, findings=[], coverage={})
            if self.reviews and r["findings"]:
                r["findings"][0]["reviews"] = self.reviews
                r["findings"][0]["review_status"] = self.reviews[-1]["decision"]
                r["summary"]["reviewed"] = 1
            return JSONResponse(r)

        async def story(request: Request) -> Response:
            if request.path_params["aid"] != NEW_AID:
                return JSONResponse(_story())
            self.polls += 1
            if self.polls == 1:
                return JSONResponse(_story("queued"))
            if self.polls < 4:
                return JSONResponse(_story("running", {"device": "desktop_1366", "stage": "cart"}))
            return JSONResponse(_story("succeeded"))

        async def evidence(request: Request) -> Response:
            return Response(PNG, media_type="image/png")

        async def targets(request: Request) -> Response:
            return JSONResponse({"targets": [
                {"id": "tgt_pl", "name": "PatternLab", "kind": "patternlab", "enabled": True,
                 "can_audit": True},
                {"id": "tgt_x", "name": "Some shop", "kind": "third_party_public",
                 "enabled": False, "can_audit": False}]})

        async def scenarios(request: Request) -> Response:
            return JSONResponse({"scenarios": [
                {"id": "sc-4ca176", "name": "base/drip_pricing-on", "family": "base",
                 "patterns": {"drip_pricing": "on"}, "title": "A fee that shows up late",
                 "featured": 0},
                {"id": "sc-75003a", "name": "base/clean", "family": "base", "patterns": {},
                 "title": "An ordinary shop", "featured": None}]})

        async def review(request: Request) -> Response:
            body = await request.json()
            rv = {"review_id": "rev_1", "reviewer": "admin", "decision": body["decision"],
                  "note": body.get("note"), "created_at": "2026-12-11T10:05:00+00:00"}
            self.reviews.append(rv)
            return JSONResponse(rv, 201)

        async def evaluations(request: Request) -> Response:
            res = Path(__file__).resolve().parents[2] / "eval" / "results"
            latest = {}
            for split in ("dev", "heldout"):
                files = sorted(res.glob(f"*-{split}.json"))
                latest[split] = json.loads(files[-1].read_text()) if files else None
            return JSONResponse({"splits": {**latest, "real_world": None},
                                 "disclaimer": DISCLAIMER})

        app = Starlette(routes=[
            Route("/v1/me", me),
            Route("/v1/session", session, methods=["POST"]),
            Route("/v1/bills", guard(bills)),
            Route("/v1/accuracy/bills", guard(verdicts)),
            Route("/v1/evaluations", guard(evaluations)),
            Route("/v1/audits", guard(audits), methods=["GET", "POST"]),
            Route("/v1/audits/{aid}/report", guard(report)),
            Route("/v1/audits/{aid}/story", guard(story)),
            Route("/v1/evidence/{eid}", guard(evidence)),
            Route("/v1/pages/{eid}", guard(evidence)),
            Route("/v1/targets", guard(targets)),
            Route("/v1/patternlab/scenarios", guard(scenarios)),
            Route("/v1/findings/{fid}/reviews", guard(review), methods=["POST"]),
            Mount("/ui", StaticFiles(directory=STATIC, html=True)),
        ])

        async def with_csp(scope: Any, receive: Any, send: Any) -> None:
            async def send_csp(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start":
                    msg["headers"] = [*msg.get("headers", []),
                                      (b"content-security-policy", UI_CSP.encode())]
                await send(msg)
            await app(scope, receive, send_csp if scope["type"] == "http" else send)
        return with_csp  # type: ignore[return-value]


@pytest.fixture(scope="module")
def stub() -> Iterator[tuple[Stub, str]]:
    s = Stub()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(s.app(), host="127.0.0.1", port=port,
                                           log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield s, f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


@pytest.fixture
def page(browser: Browser, stub: tuple[Stub, str]) -> Iterator[tuple[Page, list[str]]]:
    # The shared session browser (repo-root conftest); a fresh context per test.
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    problems: list[str] = []
    pg.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: problems.append(str(e)))
    yield pg, problems
    ctx.close()


def _sign_in(pg: Page, base: str) -> None:
    """Sign in and open the demo-shop page, where the checks these tests open are listed."""
    pg.goto(f"{base}/ui/#/sign-in")
    pg.get_by_label("Setup key").fill(TOKEN)
    pg.get_by_role("button", name="Sign in").click()
    pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
    pg.get_by_role("link", name=re.compile("demo shop")).click()
    pg.get_by_role("heading", name="Watch it shop").wait_for()


def _open_record(pg: Page) -> None:
    pg.get_by_role("link", name=re.compile("Late fee")).click()
    pg.get_by_role("link", name="Technical record and review").click()
    pg.get_by_role("heading", name="Technical record").wait_for()


def test_static_code_never_injects_html() -> None:
    js = "\n".join((STATIC / f).read_text() for f in (
        "app.js", "button.js", "icons.js", "landing.js", "lib.js", "pages.js", "record.js",
        "theme.js"))
    assert len(list(STATIC.glob("*.js"))) == 8
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                "new Function"):
        assert bad not in js, bad
    # The theme is the one thing kept in the browser's storage; no key or session is.
    assert re.findall(r"localStorage\.\w+\([^)]*\)", js) == [
        'localStorage.setItem("cl.theme", next)', 'localStorage.getItem("cl.theme")']
    assert "token" not in js.lower().replace("demo.sh token", "")
    html = (STATIC / "index.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "inline script in index.html"
    assert "style=" not in html and "http://" not in html and "https://" not in html


def test_sign_in_list_and_hostile_text(page: tuple[Page, list[str]],
                                       stub: tuple[Stub, str]) -> None:
    pg, problems = page
    s, base = stub
    pg.goto(f"{base}/ui/#/sign-in")
    pg.get_by_label("Setup key").fill("wrong-key-" + "z" * 32)
    pg.get_by_role("button", name="Sign in").click()
    pg.get_by_text("That key wasn't accepted.").wait_for()
    assert all("401" in m for m in problems), problems   # only the expected rejection
    problems.clear()
    _sign_in(pg, base)
    link = pg.get_by_role("link", name=re.compile("Late fee"))
    assert HOSTILE in link.inner_text()                     # shown as text
    assert pg.evaluate("window.__xss") is None              # never executed
    assert pg.evaluate("localStorage.length") == 0
    assert pg.evaluate("sessionStorage.length") == 0
    assert pg.evaluate("document.cookie") == "", "the session cookie must be HttpOnly"
    assert pg.locator("#disclaimer").inner_text() == DISCLAIMER
    assert not problems, problems


def test_report_drawer_and_review(page: tuple[Page, list[str]],
                                  stub: tuple[Stub, str]) -> None:
    pg, problems = page
    s, base = stub
    _sign_in(pg, base)
    _open_record(pg)
    assert pg.get_by_text("Stopped at order summary").count() == 1
    assert pg.get_by_text("Boundary not reached").count() == 1
    assert pg.get_by_role("heading", name="Drip pricing observed — needs review").count() == 1
    assert pg.get_by_text("clock_does_not_drive_timer").count() >= 1
    assert pg.get_by_text("Subscription trap: not checked yet").count() == 1
    assert pg.get_by_role("heading", name="One screen size did not finish").count() == 1
    assert pg.get_by_text("an order or payment address, which is always blocked",
                          exact=False).count() == 1
    assert pg.get_by_text("POST /api/order/place", exact=False).count() == 1
    assert pg.evaluate("window.__xss") is None
    for banned in ("confirmed", "violation", "illegal", "guilty"):
        assert banned not in pg.locator("main").inner_text().lower()

    pg.get_by_role("button", name=re.compile("Open evidence and review")).click()
    drawer = pg.locator("#drawer")
    img = drawer.get_by_role("img")
    img.wait_for()
    assert img.get_attribute("src").startswith("blob:")
    assert pg.evaluate("document.querySelector('#drawer img').naturalWidth") == 240
    assert ("ab" * 32) in drawer.inner_text()
    assert "[object" not in drawer.inner_text() and "₹49" in drawer.inner_text()
    assert s.auth_seen[-1] == "signed-in"
    drawer.get_by_label("Note (optional)").fill("Fee row visible only at the summary.")
    drawer.get_by_role("button", name="Evidence supports it").click()
    pg.get_by_text("Review saved").wait_for()
    assert s.reviews[-1]["decision"] == "agree_observed"
    assert s.reviews[-1]["note"] == "Fee row visible only at the summary."
    assert drawer.is_hidden()
    pg.get_by_text("Evidence supports it").first.wait_for()
    pg.keyboard.press("Escape")
    assert not problems, problems


def test_start_a_check_and_follow_it_to_the_result(page: tuple[Page, list[str]],
                                                   stub: tuple[Stub, str]) -> None:
    pg, problems = page
    s, base = stub
    _sign_in(pg, base)
    assert pg.get_by_role("radio").count() == 1          # only the featured shop is up front
    pg.get_by_text("More choices").click()
    pg.get_by_label("Phone").uncheck()
    s.polls = 0
    pg.get_by_role("button", name="Check this shop").click()
    pg.get_by_role("heading", name="Checking the shop now").wait_for()
    pg.get_by_text("On the computer screen: cart.").wait_for()
    now = pg.locator(".step-now")
    assert now.count() == 1 and now.inner_text().startswith("Cart")
    pg.get_by_role("heading", name="₹49 of your ₹248 bill").wait_for(timeout=15_000)
    body, key = s.audits_posted[-1]
    assert body == {"target_id": "tgt_pl", "scenario_id": "sc-4ca176",
                    "devices": ["desktop_1366"]}
    assert re.fullmatch(r"[0-9a-f]{32}", key)
    assert not problems, problems


def test_result_shows_the_bill_the_marked_charge_and_the_pages(
        page: tuple[Page, list[str]], stub: tuple[Stub, str]) -> None:
    pg, problems = page
    _, base = stub
    _sign_in(pg, base)
    pg.get_by_role("link", name=re.compile("Late fee")).click()
    pg.get_by_role("heading", name="A charge showed up late").wait_for()
    assert pg.locator(".bill .marked").all_inner_texts() == ["Handling fee", "₹49"]
    assert pg.get_by_text("Adds up correctly").count() == 1
    assert pg.get_by_text("Countdown timers. The timer could not be moved.").count() == 1
    assert pg.evaluate("window.__xss") is None
    thumbs = pg.locator("button.thumb")
    assert thumbs.count() == 2
    pg.locator(".thumb .mark").first.wait_for()
    # The mark sits where the finding points: 24 of 240 px across, 10 of 40 px down.
    left = pg.evaluate("document.querySelector('.thumb .mark').style.left")
    assert left == "10%"
    thumbs.nth(1).click()
    dialog = pg.get_by_role("dialog")
    dialog.get_by_role("heading", name="Final bill").wait_for()
    dialog.get_by_role("img", name="Final bill as the shopper saw it").wait_for()
    dialog.get_by_role("button", name="Previous page").click()
    dialog.get_by_role("heading", name="Product page").wait_for()
    pg.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    assert pg.evaluate("document.activeElement.className") == "thumb"
    pg.get_by_role("button", name="Phone").click()
    pg.get_by_text("The bill couldn't be read as text").wait_for()
    assert not problems, problems


def test_phone_layout_has_no_horizontal_overflow(browser: Browser,
                                                 stub: tuple[Stub, str]) -> None:
    s, base = stub
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                              device_scale_factor=2)
    try:
        pg = ctx.new_page()
        _sign_in(pg, base)
        pg.goto(f"{base}/ui/#/audit/{AID}")
        pg.get_by_role("heading", name="A charge showed up late").wait_for()
        pg.locator(".thumb .mark").first.wait_for()
        # Wider letters stand in for a machine with a wider font (CI's is).
        pg.evaluate("document.body.style.letterSpacing = '0.06em'")
        widest = pg.evaluate(
            """Math.max(document.documentElement.scrollWidth,
                 ...[...document.querySelectorAll('body *')].filter(e => !e.closest('.frame'))
                      .map(e => e.getBoundingClientRect().right))""")
        assert widest <= 391, widest
        assert "false" not in pg.locator("main").inner_text().split()
    finally:
        ctx.close()


def test_accuracy_page_is_plain_and_matches_the_recorded_results(
        page: tuple[Page, list[str]], stub: tuple[Stub, str]) -> None:
    pg, problems = page
    _, base = stub
    _sign_in(pg, base)
    pg.get_by_role("link", name="Accuracy").click()
    pg.get_by_role("heading", name="It caught 101 of 137 real shop tricks").wait_for()
    want = build_accuracy.summary()
    text = pg.locator("main").inner_text()
    for m in want["wording"]["patterns"].values():
        assert f"{m['found']} of {m['positive']}" in text
    pg.get_by_text("Every number, for the curious").click()
    text = pg.locator("main").inner_text()
    assert "Nobody knows yet" in text                  # no real bill has been judged
    assert "no cases" in text                          # held-out has no timer positives
    assert not problems, problems


def test_published_accuracy_file_is_built_from_the_results() -> None:
    assert json.loads((STATIC / "accuracy.json").read_text()) == build_accuracy.summary()
