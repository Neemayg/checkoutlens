"""The whole journey in a real browser against the real API and database: the landing film, Google
sign-in (Google itself is a stand-in), a pasted bill, its result, past checks and the admin page."""

import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from test_p6_api import DSN, TOKEN, seeded  # noqa: F401
from test_people_api import Google

pytest.importorskip("psycopg")
import uvicorn  # noqa: E402
from playwright.sync_api import Browser, BrowserContext, Page, Route  # noqa: E402
from test_p13_a11y import CHECKS  # noqa: E402

from checkoutlens_api.accounts import Settings  # noqa: E402
from checkoutlens_api.app import create_app  # noqa: E402

BILL = "Home / Cart\nNotebook set\n₹199.00\nDelivery ₹40\nHandling fee ₹49\nOrder total ₹288"


@pytest.fixture
def site(seeded: dict[str, Any]) -> Iterator[tuple[str, Google]]:  # noqa: F811
    google = Google()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    base = f"http://127.0.0.1:{port}"
    cfg = Settings(base, "client-1", "secret-1", frozenset({"boss@example.com"}),
                   frozenset({"asha@example.com"}))
    app = create_app(DSN, seeded["root"], TOKEN, settings=cfg, swap=google)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield base, google
    server.should_exit = True
    t.join(5)


def _open(browser: Browser, google: Google, email: str = "asha@example.com",
          **options: Any) -> tuple[BrowserContext, Page, list[str]]:
    """A fresh visitor, with a stand-in for Google's sign-in page."""
    options = {"viewport": {"width": 1280, "height": 860}, "reduced_motion": "reduce", **options}
    ctx = browser.new_context(**options)
    _say_yes(ctx, google, email)
    pg = ctx.new_page()
    problems: list[str] = []
    pg.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: problems.append(str(e)))
    return ctx, pg, problems


def _say_yes(ctx: BrowserContext, google: Google, email: str) -> None:
    """Google's page is replaced by one that says yes for `email` and sends them back."""
    def say_yes(route: Route) -> None:
        # The browser never leaves for Google: our redirect is caught and answered here.
        ours = route.fetch(max_redirects=0)
        assert ours.status == 303 and ours.headers["location"].startswith("https://accounts.google")
        q = parse_qs(urlsplit(ours.headers["location"]).query)
        google.nonce = q["nonce"][0]
        google.claims = {"email": email, "sub": "g-" + email, "name": email.split("@")[0]}
        back = f"{q['redirect_uri'][0]}?code=abc&state={q['state'][0]}"
        route.fulfill(content_type="text/html", headers={"set-cookie": ours.headers["set-cookie"]},
                      body=f"<script>location.href = {json.dumps(back)}</script>")
    ctx.route("**/auth/google/start", say_yes)


def _enter(pg: Page, base: str) -> None:
    pg.goto(f"{base}/ui/#/sign-in")
    pg.get_by_role("link", name="Continue with Google").click()
    pg.get_by_label("Paste your cart or bill").wait_for()


def _check_bill(pg: Page) -> None:
    pg.get_by_label("Paste your cart or bill").fill(BILL)
    pg.get_by_label("First price you saw").fill("239")
    pg.get_by_label("Shop, if you like").fill("Grocery app")
    pg.get_by_role("button", name="Check this bill").click()
    pg.get_by_role("heading", name="₹49 was added after you started").wait_for()


def test_the_opening_film_plays_once_can_be_skipped_and_leaves_the_page_whole(
        browser: Browser, site: tuple[str, Google]) -> None:
    base, google = site
    ctx, pg, problems = _open(browser, google, reduced_motion="no-preference")
    try:
        pg.goto(base)
        pg.locator(".film-stage").wait_for(state="attached")
        length = pg.evaluate("Math.max(...document.getAnimations().filter(a => a.effect.target"
                             ".closest('.film-stage')).map(a => a.effect.getTiming().duration))")
        assert 5000 <= length <= 7000
        pg.keyboard.press("Escape")
        assert pg.locator(".film-stage, .film-words, .film-skip").count() == 0
        assert pg.evaluate("getComputedStyle(document.body).overflow") == "visible"
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        pg.get_by_role("button", name="Play the opening again").click()
        pg.get_by_role("button", name="Skip").click()
        pg.get_by_role("link", name="How accurate is it?").first.click()
        pg.get_by_role("heading", name="It caught").wait_for()
        pg.get_by_role("link", name="CheckoutLens").click()
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        assert pg.locator(".film-stage").count() == 0, "the film plays once per visit"
        assert not problems, problems
    finally:
        ctx.close()


def test_the_film_moves_only_what_the_graphics_chip_can_move(
        browser: Browser, site: tuple[str, Google]) -> None:
    """Anything but transform and opacity is redrawn on every frame, which is felt as lag."""
    base, google = site
    ctx, pg, _ = _open(browser, google, reduced_motion="no-preference")
    try:
        pg.goto(f"{base}/ui/")
        pg.locator(".film-stage").wait_for(state="attached")
        moved = pg.evaluate("""[...new Set(document.getAnimations()
            .flatMap(a => a.effect.getKeyframes()).flatMap(k => Object.keys(k)))]
            .filter(k => !['offset', 'computedOffset', 'easing', 'composite'].includes(k))
            .sort()""")
        assert moved == ["opacity", "transform"]
    finally:
        ctx.close()


def test_no_film_for_people_who_asked_for_less_motion(browser: Browser,
                                                      site: tuple[str, Google]) -> None:
    base, google = site
    ctx, pg, _ = _open(browser, google)
    try:
        pg.goto(base)
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        pg.wait_for_timeout(300)
        assert pg.locator(".film-stage").count() == 0
    finally:
        ctx.close()


def test_from_google_sign_in_to_a_checked_bill_and_out_again(browser: Browser,
                                                             site: tuple[str, Google]) -> None:
    base, google = site
    ctx, pg, problems = _open(browser, google)
    try:
        # A deep link survives signing in; the page never holds a secret.
        _enter(pg, base)
        assert pg.evaluate("document.cookie") == ""
        pg.get_by_label("Paste your cart or bill").fill("https://www.shop.example/cart?id=7")
        pg.get_by_role("heading", name="Only you can open that cart").wait_for()
        pg.get_by_role("button", name="Paste the page instead").click()
        _check_bill(pg)
        marked = pg.locator(".marked-row")
        assert marked.count() == 1 and "Handling fee" in marked.inner_text()
        pg.get_by_role("button", name="Yes, it's right").click()
        pg.get_by_text("You marked this result as right").wait_for()
        pg.locator("#nav").get_by_text("Past checks").click()
        pg.get_by_role("heading", name="₹49 in added charges this month").wait_for()
        row = pg.get_by_role("row", name=re.compile("Grocery app"))
        assert "₹49, handling fee" in row.inner_text() and "₹288" in row.inner_text()
        pg.reload()                                     # still signed in, still there
        pg.get_by_role("link", name="Grocery app").click()
        pg.get_by_role("button", name="Delete this check").click()
        pg.get_by_role("button", name="Delete for good?").click()
        pg.get_by_text("You haven't checked a bill yet.").wait_for()
        pg.get_by_role("button", name="Sign out").click()
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        pg.goto(f"{base}/ui/#/past")
        pg.get_by_role("link", name="Continue with Google").wait_for()
        assert not problems, problems
    finally:
        ctx.close()


def test_a_wrongly_read_line_can_be_fixed(browser: Browser, site: tuple[str, Google]) -> None:
    base, google = site
    ctx, pg, _ = _open(browser, google)
    try:
        _enter(pg, base)
        pg.get_by_label("Paste your cart or bill").fill("Lamp ₹500\nTotal ₹530")
        pg.get_by_role("button", name="Fix a line").click()
        pg.get_by_role("button", name="Add a line").click()
        pg.get_by_label("Name of line 2").fill("Platform fee")
        pg.get_by_label("Type of line 2").select_option("fee")
        pg.get_by_role("button", name="Check this bill").click()
        pg.get_by_text("Give every line a name and an amount").wait_for()
        pg.get_by_label("Amount for line 2").fill("30")
        pg.get_by_role("button", name="Check this bill").click()
        pg.get_by_role("heading", name="₹30 of this bill is extra charges").wait_for()
        pg.get_by_text("The lines add up to the total.").wait_for()
    finally:
        ctx.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_new_page_is_readable_and_fits_a_phone(
        browser: Browser, site: tuple[str, Google], scheme: str) -> None:
    base, google = site
    ctx, pg, problems = _open(browser, google, "boss@example.com", color_scheme=scheme)
    found: list[str] = []

    def look(where: str) -> None:
        for w in (1280, 390):
            pg.set_viewport_size({"width": w, "height": 860})
            pg.evaluate("document.body.style.letterSpacing = '0.04em'")   # a wider font than ours
            found.extend(f"{where} {w}: {m}" for m in pg.evaluate(CHECKS))
            wide = pg.evaluate("document.documentElement.scrollWidth")
            if wide > w:
                found.append(f"{where} {w}: spills to {wide}")
        pg.set_viewport_size({"width": 1280, "height": 860})
    try:
        pg.goto(base)
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        assert pg.evaluate("document.documentElement.dataset.theme") == scheme
        look("landing")
        pg.goto(f"{base}/ui/#/sign-in")
        pg.get_by_role("link", name="Continue with Google").wait_for()
        look("sign-in")
        _enter(pg, base)
        look("check")
        pg.get_by_label("Paste your cart or bill").fill(BILL)
        pg.get_by_role("button", name="Fix a line").click()
        look("fix a line")
        _check_bill(pg)
        look("result")
        pg.get_by_role("button", name="Something's wrong").click()
        pg.get_by_label("What did we get wrong?").fill("the fee was on the first page")
        look("report a problem")
        pg.get_by_role("button", name="Send").click()
        pg.get_by_text("You marked this result as wrong").wait_for()
        for name, heading in (("past", "in added charges"), ("accuracy", "It caught"),
                              ("demo", "Watch it shop"), ("admin", "1 result to look at")):
            pg.goto(f"{base}/ui/#/{name}")
            pg.get_by_role("heading", name=heading).wait_for()
            look(name)
        assert "the fee was on the first page" in pg.locator("main").inner_text()
        assert "Grocery" not in pg.locator("main").inner_text()
        pg.locator("#theme").click()
        assert pg.evaluate("document.documentElement.dataset.theme") != scheme
        assert not found, "\n".join(found)
        assert not problems, problems
    finally:
        ctx.close()
