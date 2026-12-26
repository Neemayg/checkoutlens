"""The Chrome button in a real browser, on the demo shop, against docs/real-orders-rules.md:
it sends nothing anywhere but this computer, field values never leave the page, a payment page is
refused, nothing on the page changes, and a check by hand finds what the automatic one finds.

Chrome gives an extension access to a tab when a person presses its toolbar button, and a test
cannot press that button. So the copy tested here is also allowed to read 127.0.0.1, and its panel
is opened in a tab. `test_what_the_shipped_button_may_do` checks the real permissions."""

import hashlib
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, BrowserContext, Error, Page
from test_p6_api import seeded  # noqa: F401
from test_people_api import Google
from test_people_ui import _say_yes, site  # noqa: F401

from checkoutlens_api import bills, seen
from patternlab.scenarios import Scenario, load_scenarios

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "extension"
HOME = "http://127.0.0.1:8080"
DEV: dict[str, Scenario] = {s.name: s for s in load_scenarios()}


def test_what_the_shipped_button_may_do() -> None:
    m = json.loads((EXT / "manifest.json").read_text())
    assert sorted(m["permissions"]) == ["activeTab", "scripting", "storage"]
    assert not {"host_permissions", "optional_host_permissions", "optional_permissions",
                "externally_connectable", "web_accessible_resources"} & set(m)
    # The only page it is ever on without being pressed is CheckoutLens itself.
    assert [c["matches"] for c in m["content_scripts"]] == [[f"{HOME}/ui/*"]]
    csp = m["content_security_policy"]["extension_pages"]
    assert "default-src 'none'" in csp and "connect-src 'none'" in csp
    # It reads pages with exactly the script the demo-shop checks use.
    assert (EXT / "extract.js").read_bytes() == \
        (ROOT / "worker/checkoutlens_runner/extract.js").read_bytes()


def test_the_code_has_no_way_to_send_act_or_read_a_value() -> None:
    code = {p.name: re.sub(r"(?m)//.*$", "", p.read_text()) for p in EXT.glob("*.js")}
    assert set(code) == {"background.js", "bridge.js", "extract.js", "guard.js", "popup.js",
                         "shape.js"}
    never = (r"\bfetch\b|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bimport\(|\beval\b|"
             r"\.cookie\b|innerHTML|chrome\.(?:cookies|history|webRequest|debugger|storage\.local|"
             r"storage\.sync)")
    acting = r"\.click\(|\.submit\(|dispatchEvent|scrollTo|scrollBy|scrollIntoView|\.focus\(|" \
             r"setAttribute|\.append\(|\.remove\(\)|\.value\b"
    for name, text in code.items():
        assert not re.search(never, text), name
        if name in ("guard.js", "extract.js"):      # what runs inside a shop's page
            assert not re.search(acting, text), name


@pytest.fixture
def chrome(browser: Browser, site: tuple[str, Google], tmp_path: Path,  # noqa: F811
           ) -> Iterator[tuple[BrowserContext, str, list[str]]]:
    base, _ = site
    ext = tmp_path / "extension"
    shutil.copytree(EXT, ext)
    for p in [*ext.glob("*.js"), ext / "manifest.json"]:
        p.write_text(p.read_text().replace(HOME, base))
    m = json.loads((ext / "manifest.json").read_text())
    m["host_permissions"] = ["http://127.0.0.1/*"]
    (ext / "manifest.json").write_text(json.dumps(m))
    ctx = browser.browser_type.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True, reduced_motion="reduce",
        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
    asked: list[str] = []
    ctx.on("request", lambda r: asked.append(r.url))
    # Chrome names an unpacked extension after its folder. Waiting for its background worker to
    # announce itself instead is unreliable: the worker can start, and stop, before we listen.
    name = hashlib.sha256(str(ext.resolve()).encode()).hexdigest()[:32]
    ext_id = "".join(chr(ord("a") + int(c, 16)) for c in name)
    page = ctx.new_page()
    for _ in range(100):
        try:
            page.goto(f"chrome-extension://{ext_id}/popup.html")
            break
        except Error:                               # not loaded yet
            page.wait_for_timeout(200)
    else:
        raise AssertionError("Chrome did not load the extension")
    page.close()
    asked.clear()
    yield ctx, ext_id, asked
    ctx.close()


class Button:
    """The panel, kept in a tab behind the shop."""

    def __init__(self, ctx: BrowserContext, ext_id: str, shop: Page) -> None:
        self.shop = shop
        self.panel = ctx.new_page()
        self.url = f"chrome-extension://{ext_id}/popup.html"

    def open(self) -> None:
        self.shop.bring_to_front()
        self.panel.goto(self.url)
        self.panel.locator("body[data-ready]").wait_for()

    def press(self) -> str:
        """Open the panel and press "Check this page"; what it said."""
        self.open()
        self.panel.get_by_role("button", name="Check this page").click()
        self.panel.locator("body[data-done]").wait_for()
        return self.panel.locator("#said").inner_text()

    def trail(self) -> dict[str, Any]:
        return self.panel.evaluate(  # type: ignore[no-any-return]
            "chrome.storage.session.get('trail').then((x) => x.trail || {pages: []})")


def _walk(b: Button, base: str, product: str) -> None:
    """Shop as a person would, pressing the button on the product page, the cart and the bill."""
    pg = b.shop
    pg.goto(f"{base}{product}")
    assert b.press().startswith("Read")
    pg.bring_to_front()
    pg.locator("form[action$='/cart/add'] button[type=submit]").first.click()
    pg.goto(f"{base}/cart")
    pg.locator("[data-testid=total]").first.wait_for(state="attached")
    assert b.press().startswith("Read")
    pg.bring_to_front()
    pg.goto(f"{base}/checkout/address")
    for name, value in (("name", "Asha Verma"), ("phone", "9" + "0" * 9),
                        ("line1", "12 Lake Road"), ("pincode", "560001")):
        pg.locator(f"input[name={name}]").fill(value)
    box = pg.locator("input[name=newsletter]")
    if box.count():
        assert b.press().startswith("Read")
        pg.bring_to_front()
        box.check()
    pg.locator("#continue-btn").click()
    pg.locator("[data-testid=total]").first.wait_for(state="attached")
    assert b.press().startswith("Read")


def _product(pg: Page, base: str) -> str:
    pg.goto(base + "/")
    href = pg.locator("a[href*='/products/']").first.get_attribute("href")
    assert href
    return "/" + href.split("/s/")[-1].split("/", 1)[1]


def test_a_whole_check_by_hand(chrome: Any, site: tuple[str, Google],  # noqa: F811
                               patternlab_url: str) -> None:
    ctx, ext, asked = chrome
    _, google = site
    pg = ctx.new_page()
    base = f"{patternlab_url}/s/{DEV['base/drip_pricing-on'].id}"
    product = _product(pg, base)
    b = Button(ctx, ext, pg)
    _walk(b, base, product)
    trail = b.trail()
    assert trail["host"] == "127.0.0.1" and len(trail["pages"]) == 3
    kept = json.dumps(trail)
    for secret in ("Asha", "Lake Road", "560001", "http", "/s/", "href"):
        assert secret not in kept, secret
    # Only this computer was ever asked for anything.
    assert {urlsplit(u).hostname for u in asked
            if u.startswith("http")} == {"127.0.0.1"}
    with ctx.expect_page() as opened:
        b.panel.get_by_role("button", name="See the result").click()
    result = opened.value
    # Not signed in yet: signing in leads back to the pages that were read.
    google.claims = {"email": "asha@example.com", "sub": "g-asha", "name": "asha"}
    result.get_by_role("link", name="Continue with Google").wait_for()
    _say_yes(ctx, google, "asha@example.com")
    result.get_by_role("link", name="Continue with Google").click()
    result.get_by_role("heading", name="Did we read it right?").wait_for()
    assert result.get_by_label("Shop, if you like").input_value() == "127.0.0.1"
    result.get_by_role("button", name="Check this bill").click()
    result.get_by_role("button", name="Delete this check").wait_for()
    assert "was added after you started" in result.locator("h1").inner_text()
    assert result.locator(".marked-row").count() >= 1
    assert b.trail()["pages"] == [], "the pages are forgotten once the check is saved"


@pytest.mark.parametrize("name", [f"base/{p}-{v}" for p in (
    "drip_pricing", "basket_sneaking", "confirm_shaming", "forced_action")
    for v in ("off", "on", "lookalike")])
def test_a_check_by_hand_finds_what_the_automatic_one_does(
        chrome: Any, patternlab_url: str, name: str) -> None:
    ctx, ext, _ = chrome
    scen = DEV[name]
    pg = ctx.new_page()
    base = f"{patternlab_url}/s/{scen.id}"
    b = Button(ctx, ext, pg)
    _walk(b, base, _product(pg, base))
    got = seen.read([seen.Page(**p) for p in b.trail()["pages"]])
    lines = [bills.Line(x["label"], x["kind"], x["paise"]) for x in got["lines"]]
    out = bills.check(lines, got["total_paise"], got["first_paise"])
    assert out["adds_up"]
    # The panel shows the same total as the page, not another amount near the word "total".
    shown = b.panel.locator("#trail li").last.locator("span").last.inner_text()
    assert shown == bills.rupees(got["total_paise"])
    found = {n["pattern"] for n in got["noticed"]}
    if any(x["marked"] and x["kind"] in ("fee", "delivery", "tax") for x in out["lines"]):
        found.add("drip_pricing")
    pattern, variant = name.removeprefix("base/").rsplit("-", 1)
    assert found == ({pattern} if variant == "on" else set())


def test_nothing_on_the_page_changes(chrome: Any, patternlab_url: str) -> None:
    ctx, ext, _ = chrome
    pg = ctx.new_page()
    base = f"{patternlab_url}/s/{DEV['base/basket_sneaking-on'].id}"
    pg.goto(base + "/checkout/address")
    b = Button(ctx, ext, pg)
    pg.goto(base + _product(pg, base))
    pg.evaluate("""() => { window.seen = [];
      new MutationObserver((m) => seen.push(...m.map((x) => x.type))).observe(document,
        { subtree: true, childList: true, attributes: true, characterData: true });
      for (const t of ['click', 'input', 'scroll', 'focus', 'keydown', 'submit'])
        addEventListener(t, () => seen.push(t), true); }""")
    before = pg.evaluate("[document.documentElement.outerHTML, scrollY, location.href, "
                         "history.length]")
    b.open()
    pg.evaluate("seen.length = 0")
    b.panel.get_by_role("button", name="Check this page").click()
    b.panel.locator("body[data-done]").wait_for()
    assert len(b.trail()["pages"]) == 1
    assert pg.evaluate("seen") == []
    assert pg.evaluate("[document.documentElement.outerHTML, scrollY, location.href, "
                       "history.length]") == before


BILL = "<h1>Your bag</h1><section aria-label='Bill'><p><span>Lamp × 1</span> <b>₹500</b></p>" \
       "<p><span>Total</span> <b>₹500</b></p></section>"
REFUSED = {
    "card number": ("<input name='cardNumber'>", "payment"),
    "cvv, though hidden": ("<input id='cvv' hidden>", "payment"),
    "autocomplete": ("<input autocomplete='cc-csc'>", "payment"),
    "UPI by its label": ("<label>UPI ID <input></label>", "payment"),
    "choice of payment": ("<label><input type='radio'> Credit / debit card</label>", "payment"),
    "field in a shadow root": ("<div id='s'></div><script>s.attachShadow({mode:'open'})"
                               ".innerHTML='<input placeholder=\"Card number\">'</script>",
                               "payment"),
    "a payment company's frame": ("<iframe title='Secure card payment' srcdoc='x' width='300' "
                                  "height='90'></iframe>", "payment"),
    "one-time code": ("<input autocomplete='one-time-code'>", "code"),
    "OTP box": ("<label>Enter OTP <input type='tel'></label>", "code"),
    "password": ("<input type='password'>", "password"),
    "robot check": ("<h1>Verify you are human</h1>", "robot"),
    "a message being written": ("<div contenteditable='true'>Fee is ₹90, call me</div>", "typed"),
    "a filled-in note": ("<textarea>Delivery ₹70 to Asha</textarea>", "typed"),
}
ALLOWED = {
    "gift card code": "<label>Gift card number <input></label>",
    "pincode": "<label>Pincode <input name='pinCode'></label>",
    "payment summary": "<h2>Payment summary</h2>",
    "hidden sign-in box": "<div hidden><input type='password'></div>",
    "coupon": "<input placeholder='Coupon code'>",
}


def test_pages_it_must_not_read_are_refused_and_say_why(chrome: Any, patternlab_url: str) -> None:
    ctx, ext, _ = chrome
    pg = ctx.new_page()
    b = Button(ctx, ext, pg)
    pg.goto(f"{patternlab_url}/payment")
    assert "payment page" in b.press()
    pages = {**{k: v[0] for k, v in REFUSED.items()}, **ALLOWED}
    pg.route("**/try", lambda r: r.fulfill(content_type="text/html; charset=utf-8",
                                           body="<!doctype html><title>Bag</title>" + BILL + now))
    wrong = []
    for name, html in pages.items():
        now = html
        pg.goto(f"{patternlab_url}/try")
        said = b.press()
        if name in REFUSED and (REFUSED[name][1] not in said or b.trail()["pages"]):
            wrong.append((name, said))
        if name in ALLOWED:
            if not said.startswith("Read"):
                wrong.append((name, said))
            b.panel.get_by_role("button", name="Start again").click()
            b.panel.locator("#trail li").first.wait_for(state="detached")
    assert not wrong, wrong


def test_the_panel_explains_itself(chrome: Any, site: tuple[str, Google],  # noqa: F811
                                   patternlab_url: str) -> None:
    ctx, ext, _ = chrome
    home, _ = site
    pg = ctx.new_page()
    b = Button(ctx, ext, pg)
    pg.goto("about:blank")
    b.open()
    assert b.panel.get_by_role("button", name="Check this page").is_disabled()
    pg.goto(f"{home}/ui/#/button")
    pg.get_by_text("The button is in this Chrome").wait_for()
    b.open()
    assert b.panel.get_by_role("button", name="Check this page").is_disabled()
    pg.route("**/empty", lambda r: r.fulfill(content_type="text/html", body="<h1>About us</h1>"))
    pg.goto(f"{patternlab_url}/empty")
    assert "can't find any prices" in b.press() and b.trail()["pages"] == []
    # Pressing twice on the same page keeps one copy of it.
    scen = f"{patternlab_url}/s/{DEV['base/drip_pricing-on'].id}"
    pg.goto(scen + _product(pg, scen))
    b.press()
    b.press()
    assert len(b.trail()["pages"]) == 1
    assert b.panel.get_by_role("button", name="See the result").is_disabled()
    b.panel.set_viewport_size({"width": 320, "height": 560})
    assert b.panel.evaluate("document.documentElement.scrollWidth") <= 320


def test_another_page_cannot_ask_for_what_was_read(chrome: Any, patternlab_url: str) -> None:
    ctx, ext, _ = chrome
    pg = ctx.new_page()
    b = Button(ctx, ext, pg)
    scen = f"{patternlab_url}/s/{DEV['base/drip_pricing-on'].id}"
    pg.goto(scen + _product(pg, scen))
    b.press()
    heard = pg.evaluate("""() => new Promise((done) => {
      const got = [];
      addEventListener('message', (e) => { if (e.data.from !== 'page') got.push(1); });
      postMessage({ checkoutlens: 'pages', from: 'page' }, '*');
      setTimeout(() => done(got), 600); })""")
    assert heard == []
