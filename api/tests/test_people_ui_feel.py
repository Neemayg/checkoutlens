"""What the pages do under the pointer: every control answers, examples can be played with, and the
dark theme is dark."""

from typing import Any

import pytest
from playwright.sync_api import Browser, Page
from test_p6_api import seeded  # noqa: F401
from test_people_api import Google
from test_people_ui import _check_bill, _enter, _open, site  # noqa: F401

# How a control looks: itself, its drawn-on layers and everything inside it.
LOOKS = """async e => {
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const box = e.closest('li') || e;
  const look = (x, p) => { const s = getComputedStyle(x, p);
    return [s.transform, s.color, s.backgroundColor, s.backgroundSize, s.borderColor,
            s.textDecorationLine, s.textDecorationThickness, s.opacity].join('|'); };
  return [box, ...box.querySelectorAll('*')]
    .flatMap(x => [null, '::before', '::after'].map(p => look(x, p))).join('~'); }"""


def _dull(pg: Page, where: str) -> list[str]:
    """Controls that look the same with the pointer on them."""
    out = []
    controls = pg.locator("header a, header button, main button:enabled, main a, main summary")
    for i in range(controls.count()):
        c = controls.nth(i)
        if not c.is_visible() or "true" == c.get_attribute("aria-pressed") \
                or c.get_attribute("aria-current"):
            continue
        pg.mouse.move(0, 0)
        before = c.evaluate(LOOKS)
        c.hover()
        if c.evaluate(LOOKS) == before:
            out.append(f"{where}: {c.inner_text() or c.get_attribute('aria-label')}")
    return out


def test_every_control_answers_the_pointer(browser: Browser,
                                           site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, problems = _open(browser, google, "boss@example.com")
    try:
        pg.goto(base)
        pg.get_by_role("heading", name="Is your cart charging you extra?").wait_for()
        dull = _dull(pg, "landing")
        _enter(pg, base)
        dull += _dull(pg, "check")
        _check_bill(pg)
        dull += _dull(pg, "result")
        for name, heading in (("past", "in added charges"), ("accuracy", "It caught"),
                              ("demo", "Watch it shop"), ("admin", "All quiet"),
                              ("button", "Check a bill without")):
            pg.goto(f"{base}/ui/#/{name}")
            pg.get_by_role("heading", name=heading).wait_for()
            dull += _dull(pg, name)
        assert not dull, "\n".join(dull)
        assert not problems, problems
    finally:
        ctx.close()


def test_the_front_page_bills_can_be_played_with(browser: Browser,
                                                 site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, problems = _open(browser, google)
    try:
        pg.goto(base)
        pg.get_by_role("button", name="Movie tickets").click()
        total = pg.locator(".hero .paper-sum")
        assert total.inner_text() == "₹561"
        pg.get_by_role("button", name="Donation").hover()
        pg.get_by_text("This was ticked for you").wait_for()
        pg.get_by_role("button", name="Take it off").click()
        assert total.inner_text() == "₹559"
        pg.get_by_role("button", name="Put it back").click()
        assert total.inner_text() == "₹561"
        pg.get_by_label("Orders a week").fill("7")
        pg.get_by_label("Extra charges on each").fill("50")
        assert pg.locator(".year").inner_text() == "₹18,200"
        assert not problems, problems
    finally:
        ctx.close()


def test_a_result_explains_a_charge_where_you_point(browser: Browser,
                                                    site: tuple[str, Google]) -> None:  # noqa: F811
    base, google = site
    ctx, pg, _ = _open(browser, google)
    try:
        _enter(pg, base)
        _check_bill(pg)
        assert pg.locator(".said").inner_text().split() == [
            "You", "saw", "₹239", "You", "pay", "₹288"]
        pg.locator(".marked-row button").hover()
        assert "Handling fee, ₹49" in pg.locator(".tell").inner_text()
        pg.get_by_role("button", name="₹239, the first price").hover()
        assert "₹239" in pg.locator(".split-note").inner_text()
    finally:
        ctx.close()


def _light(rgb: str) -> float:
    parts = [float(v) / 255 for v in rgb[rgb.index("(") + 1:-1].split(",")[:3]]
    r, g, b = (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in parts)
    return .2126 * r + .7152 * g + .0722 * b


@pytest.mark.parametrize("page", ["", "sign-in", "check", "past", "demo", "accuracy"])
def test_the_dark_theme_is_dark(browser: Browser, site: tuple[str, Google],  # noqa: F811
                                page: str) -> None:
    base, google = site
    ctx, pg, _ = _open(browser, google, color_scheme="dark")
    try:
        if page not in ("", "sign-in"):
            _enter(pg, base)
        pg.goto(f"{base}/ui/#/{page}")
        pg.reload()
        pg.wait_for_function("p => document.body.dataset.page === (p || 'landing')", arg=page)
        pg.locator("main h1").wait_for()
        found: list[Any] = pg.evaluate("""() => [document.body, ...document.querySelectorAll(
            'main section, main [data-field]')].map(e => getComputedStyle(e).backgroundColor)
            .filter(c => !c.endsWith(', 0)'))""")
        assert found and max(_light(c) for c in found) < .02, found
    finally:
        ctx.close()
