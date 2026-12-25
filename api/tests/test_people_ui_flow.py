"""How the pages behave while someone moves around: tabs on a phone, answers that arrive late, a
list that refreshes, and what past checks say about bills with and without a first price."""

import re

import pytest
from playwright.sync_api import Browser, Page, Route
from test_p6_api import seeded  # noqa: F401
from test_people_api import Google
from test_people_ui import _check_bill, _enter, _open, site  # noqa: F401

THREE_FEES = "Vegetables ₹643\nHandling fee ₹15\nRain surcharge ₹25\nLate night fee ₹10\nTotal ₹693"


def _bill(pg: Page, text: str, first: str, shop: str) -> None:
    pg.goto(pg.url.split("#")[0] + "#/check")
    pg.get_by_label("Paste your cart or bill").fill(text)
    pg.get_by_label("First price you saw").fill(first)
    pg.get_by_label("Shop, if you like").fill(shop)
    pg.get_by_role("button", name="Check this bill").click()
    pg.get_by_role("button", name="Delete this check").wait_for()


def test_past_checks_say_what_each_bill_showed(browser: Browser,
                                               site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, problems = _open(browser, google)
    try:
        _enter(pg, base)
        _bill(pg, THREE_FEES, "643", "Grocery app")
        # The same advice for three fees is given once.
        assert pg.locator(".concern").count() == 1
        assert "Rain surcharge, ₹25" in pg.locator(".concern").inner_text()
        _bill(pg, "Shirt ₹999\nGift wrap ₹99\nTotal ₹1098", "", "Clothes shop")
        _bill(pg, "Pens ₹239\nTotal ₹239", "239", "Stationery shop")
        pg.goto(f"{base}/ui/#/past")
        row = {n: pg.get_by_role("row", name=re.compile(n)) for n in
               ("Grocery", "Clothes", "Stationery")}
        row["Grocery"].wait_for()
        assert "₹50, handling fee, rain surcharge and late night fee" in row["Grocery"].inner_text()
        assert "Extra charges: gift wrap" in row["Clothes"].inner_text()
        assert "Nothing" in row["Stationery"].inner_text()
        pg.goto(f"{base}/ui/#/check")
        pg.get_by_role("link", name=re.compile("Clothes shop.*Has extra charges")).wait_for()
        assert not problems, problems
    finally:
        ctx.close()


def test_a_late_answer_never_replaces_the_page_you_moved_to(
        browser: Browser, site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, problems = _open(browser, google)

    held: list[Route] = []
    try:
        _enter(pg, base)
        ctx.route("**/v1/bills", lambda r: held.append(r))
        pg.evaluate("location.hash = '#/past'")
        pg.wait_for_timeout(100)
        pg.evaluate("location.hash = '#/accuracy'")
        pg.get_by_role("heading", name="It caught").wait_for()
        assert len(held) == 1
        held[0].continue_()                             # the answer for the page they left
        pg.wait_for_timeout(700)
        assert pg.get_by_role("heading", name="It caught").count() == 1
        assert not problems, problems
    finally:
        ctx.close()


def test_a_running_demo_check_refreshes_only_its_own_list(
        browser: Browser, site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, _ = _open(browser, google)
    asked = []

    def running(route: Route) -> None:
        asked.append(1)
        got = route.fetch().json()
        audit = {"audit_id": "00000000-0000-4000-8000-000000000001", "shop": "Demo",
                 "title": "A late fee", "created_at": "2026-12-25T01:00:00+00:00",
                 "status": "running" if len(asked) < 2 else "succeeded", "to_look_at": 0,
                 "observed": 0, "devices": ["desktop_1366"], "finished_at": None}
        route.fulfill(json={**got, "audits": [audit]})
    try:
        _enter(pg, base)
        _check_bill(pg)
        ctx.route(re.compile(r"/v1/audits\?limit=100"), running)
        pg.goto(f"{base}/ui/#/past")
        pg.get_by_role("button", name="Delete all my bills now").click()
        sure = pg.get_by_role("button", name=re.compile("for good"))
        sure.wait_for()
        pg.wait_for_timeout(6000)
        assert len(asked) >= 2 and sure.count() == 1, "the question was wiped by a refresh"
    finally:
        ctx.close()


def test_on_a_phone_the_tabs_sit_at_the_bottom_with_every_page_in_reach(
        browser: Browser, site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, _ = _open(browser, google, "boss@example.com", viewport={"width": 390, "height": 844})
    try:
        _enter(pg, base)
        tabs = pg.locator("#nav .tabs")
        box = tabs.bounding_box()
        assert box is not None and box["y"] + box["height"] == pytest.approx(844, abs=1)
        assert tabs.get_by_role("link").count() == 5
        for name, page in (("Demo shops", "demo"), ("Accuracy", "accuracy"), ("Admin", "admin"),
                           ("Past checks", "past"), ("Check a bill", "check")):
            tabs.get_by_role("link", name=name).click()
            pg.wait_for_function("p => document.body.dataset.page === p", arg=page)
            here = tabs.locator("[aria-current=page]")
            assert here.count() == 1 and name in here.inner_text()
        # The admin table shows every column without sideways scrolling.
        tabs.get_by_role("link", name="Admin").click()
        pg.locator("[aria-label=People]").wait_for()
        assert pg.evaluate("(() => { const e = document.querySelector('[aria-label=People]');"
                           "return e.scrollWidth <= e.clientWidth; })()")
        # The last line of a page can be scrolled clear of the tabs.
        pg.evaluate("scrollTo(0, document.body.scrollHeight)")
        foot = pg.locator(".foot p, .foot").last.evaluate(
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            "return r.getBoundingClientRect().bottom; }")
        assert foot <= box["y"]
    finally:
        ctx.close()


@pytest.mark.parametrize("size", [(1280, 860), (390, 844)])
def test_no_press_is_lost_while_something_is_moving(
        browser: Browser, site: tuple[str, Google], size: tuple[int, int]) -> None:  # noqa: F811
    """While one page gives way to the next, the browser holds back clicks unless told not to."""
    base, google = site
    ctx, pg, problems = _open(browser, google, "boss@example.com", reduced_motion="no-preference",
                              viewport={"width": size[0], "height": size[1]})
    try:
        _enter(pg, base)
        pg.wait_for_timeout(600)

        def middle(where: str, n: int) -> tuple[float, float]:
            box = pg.locator(where).nth(n).bounding_box()
            assert box is not None
            return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        tabs = [middle("#nav .tabs a", i) for i in range(5)]
        theme = middle("#theme", 0)
        pg.evaluate("""() => { window.heard = { theme: 0, tab: 0 };
          addEventListener('click', (e) => { if (e.target.closest('#theme')) heard.theme += 1;
            if (e.target.closest('.tabs a')) heard.tab += 1; }, true); }""")
        for _ in range(8):
            pg.mouse.click(*theme)
            pg.wait_for_timeout(120)
        for i in range(15):
            pg.mouse.click(*tabs[(i * 2 + 1) % 5])
            pg.wait_for_timeout(120)
        assert pg.evaluate("heard") == {"theme": 8, "tab": 15}
        pg.wait_for_function("document.body.dataset.page === 'admin'")
        assert pg.evaluate("document.documentElement.dataset.theme") == "light"
        pg.wait_for_function("!document.documentElement.classList.contains('theming')")
        assert not problems
    finally:
        ctx.close()


def test_page_files_are_checked_not_downloaded_again(
        browser: Browser, site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, _ = _open(browser, google)
    try:
        for path in ("/ui/app.js", "/ui/app.css", "/ui/"):
            first = ctx.request.get(base + path)
            assert first.headers["cache-control"] == "no-cache", path
            again = ctx.request.get(base + path, headers={"if-none-match": first.headers["etag"]})
            assert again.status == 304, path
            assert "default-src 'none'" in again.headers["content-security-policy"]
        for path in ("/v1/me", "/healthz"):
            assert ctx.request.get(base + path).headers["cache-control"] == "no-store", path
    finally:
        ctx.close()
