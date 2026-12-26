# ruff: noqa: E501
"""Dashboard accessibility audit, run in a real browser on every page and on the drawer.

No external audit tool is available offline, so these are explicit WCAG-style checks:
document language and title, landmarks, one h1 and no skipped heading levels, accessible
names for every control and image, unique ids, text contrast at AA (4.5:1, 3:1 for large
text), keyboard reachability and visible focus, focus management in the evidence drawer,
status messages announced politely, and reduced-motion handling. It does not replace a
manual screen-reader pass; that stays listed as Manual in docs/accessibility.md.
"""

import re
from typing import Any

from playwright.sync_api import Page
from test_p7_ui import _open_record, _sign_in, page, stub  # noqa: F401

CHECKS = r"""
() => {
  const out = [];
  const q = (s) => [...document.querySelectorAll(s)];
  if (!document.documentElement.lang) out.push("html has no lang");
  if (!document.title.trim()) out.push("no document title");
  if (!document.querySelector("main")) out.push("no main landmark");
  if (!document.querySelector("header, [role=banner]")) out.push("no banner landmark");
  if (!document.querySelector("nav")) out.push("no nav landmark");
  const h1 = q("h1").filter(e => e.offsetParent !== null);
  if (h1.length !== 1) out.push("expected exactly one visible h1, found " + h1.length);
  let prev = 0;
  for (const h of q("main h1, main h2, main h3, main h4")) {
    const n = Number(h.tagName[1]);
    if (prev && n > prev + 1) out.push("heading level skips from h" + prev + " to h" + n + ": " + h.textContent.slice(0, 40));
    prev = n;
  }
  const ids = {};
  for (const e of q("[id]")) { ids[e.id] = (ids[e.id] || 0) + 1; }
  for (const [k, v] of Object.entries(ids)) if (v > 1) out.push("duplicate id " + k);
  const name = (e) => {
    const lb = e.getAttribute("aria-labelledby");
    if (lb) return lb.split(/\s+/).map(i => (document.getElementById(i) || {}).textContent || "").join(" ").trim();
    if (e.getAttribute("aria-label")) return e.getAttribute("aria-label").trim();
    if (e.labels && e.labels.length) return [...e.labels].map(l => l.textContent).join(" ").trim();
    if (e.tagName === "IMG") return (e.getAttribute("alt") || "").trim();
    return (e.textContent || "").trim();
  };
  for (const e of q("a[href], button, input:not([type=hidden]), select, textarea, img")) {
    if (e.offsetParent === null && e.tagName !== "IMG") continue;
    // An image marked decorative inside a control that is itself named.
    if (e.tagName === "IMG" && e.getAttribute("alt") === "" && e.closest("button") && name(e.closest("button"))) continue;
    if (!name(e)) out.push("no accessible name: <" + e.tagName.toLowerCase() + "> " + (e.className || e.id || ""));
  }
  for (const i of q("img")) if (!i.hasAttribute("alt")) out.push("img without alt attribute");
  // Contrast
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const parse = (s) => { const m = s.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(",").map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; };
  // The highlighter is a one-colour gradient, so read its colour when it is fully drawn.
  const drawn = (n) => { const cs = getComputedStyle(n); return cs.backgroundImage.startsWith("linear-gradient") && cs.backgroundSize.startsWith("100%") ? parse(cs.backgroundImage) : null; };
  const bgOf = (e) => { let n = e; while (n) { const g = drawn(n); if (g) return g; const c = parse(getComputedStyle(n).backgroundColor); if (c && c[3] > .5) return c; n = n.parentElement; } return [255, 255, 255, 1]; };
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const t = walker.currentNode; if (!t.textContent.trim()) continue;
    const e = t.parentElement; if (!e || e.offsetParent === null && getComputedStyle(e).position !== "fixed") continue;
    if (getComputedStyle(e).visibility === "hidden" || getComputedStyle(e).opacity === "0") continue;
    const cs = getComputedStyle(e); const fg = parse(cs.color); const bg = bgOf(e);
    if (!fg) continue;
    const a = lum(fg) , b = lum(bg); const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    const px = parseFloat(cs.fontSize); const bold = Number(cs.fontWeight) >= 700;
    const need = (px >= 24 || (px >= 18.66 && bold)) ? 3 : 4.5;
    const key = e.className + "|" + cs.color + "|" + bg.join();
    if (ratio < need && !seen.has(key)) { seen.add(key); out.push("low contrast " + ratio.toFixed(2) + " (need " + need + "): ." + e.className + " '" + t.textContent.trim().slice(0, 30) + "'"); }
  }
  return out;
}
"""


def _audit(pg: Page, where: str) -> list[str]:
    return [f"{where}: {m}" for m in pg.evaluate(CHECKS)]


def test_every_page_passes_the_structural_and_contrast_checks(
        page: tuple[Page, list[str]], stub: Any) -> None:  # noqa: F811
    pg, _ = page
    _, base = stub
    problems: list[str] = []
    pg.goto(f"{base}/ui/#/sign-in")
    pg.get_by_label("Setup key").wait_for()
    problems += _audit(pg, "sign-in")
    _sign_in(pg, base)
    problems += _audit(pg, "start page")
    pg.get_by_role("link", name=re.compile("Late fee")).click()
    pg.locator(".thumb .mark").first.wait_for()
    problems += _audit(pg, "result")
    pg.locator("button.thumb").last.click()
    pg.get_by_role("dialog").get_by_role("img").wait_for()
    problems += _audit(pg, "page picture")
    pg.keyboard.press("Escape")
    pg.get_by_role("link", name="Technical record and review").click()
    pg.get_by_role("heading", name="Technical record").wait_for()
    problems += _audit(pg, "report")
    pg.get_by_role("button", name=re.compile("Open evidence and review")).click()
    pg.locator("#drawer img").wait_for()
    problems += _audit(pg, "evidence drawer")
    pg.keyboard.press("Escape")
    pg.get_by_role("link", name="Past checks").click()
    pg.get_by_role("heading", name="Past checks").wait_for()
    problems += _audit(pg, "past checks")
    pg.get_by_role("link", name="Accuracy").click()
    pg.get_by_role("heading", name="It caught").wait_for()
    pg.get_by_text("Every number, for the curious").click()
    problems += _audit(pg, "accuracy")
    pg.goto(f"{base}/ui/#/button")
    pg.get_by_role("heading", name="Add it to Chrome").wait_for()
    problems += _audit(pg, "Chrome button")
    assert not problems, "\n".join(problems)


def test_keyboard_can_reach_every_control_and_focus_is_visible(
        page: tuple[Page, list[str]], stub: Any) -> None:  # noqa: F811
    pg, _ = page
    _, base = stub
    _sign_in(pg, base)
    _open_record(pg)
    expected = pg.evaluate(
        "[...document.querySelectorAll('a[href], button:not([disabled]), input, select, textarea')]"
        ".filter(e => e.offsetParent !== null).length")
    reached: set[str] = set()
    for _ in range(expected + 5):
        pg.keyboard.press("Tab")
        info = pg.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null;
            const cs = getComputedStyle(e); const idx = [...document.querySelectorAll('*')].indexOf(e);
            return {idx: String(idx), outline: cs.outlineStyle + ' ' + cs.outlineWidth, ring: cs.boxShadow}; }""")
        if info:
            reached.add(info["idx"])
            assert "none" not in info["outline"] or info["ring"] != "none", info
    assert len(reached) >= expected, f"tab reached {len(reached)} of {expected} controls"


def test_drawer_moves_focus_in_and_returns_it_on_escape(
        page: tuple[Page, list[str]], stub: Any) -> None:  # noqa: F811
    pg, _ = page
    _, base = stub
    _sign_in(pg, base)
    _open_record(pg)
    opener = pg.get_by_role("button", name=re.compile("Open evidence and review"))
    opener.focus()
    opener.press("Enter")
    pg.locator("#drawer").wait_for(state="visible")
    assert pg.evaluate("document.querySelector('#drawer').contains(document.activeElement)")
    pg.keyboard.press("Escape")
    pg.locator("#drawer").wait_for(state="hidden")
    assert pg.evaluate("document.activeElement.textContent").strip().startswith("Open evidence")


def test_status_messages_are_announced_and_motion_respects_the_user(
        page: tuple[Page, list[str]], stub: Any) -> None:  # noqa: F811
    pg, _ = page
    _, base = stub
    pg.goto(f"{base}/ui/")
    assert pg.locator("#toast").get_attribute("aria-live") == "polite"
    assert pg.locator("#toast").get_attribute("role") == "status"
    css = (pg.evaluate("fetch('app.css').then(r => r.text())"))
    assert "prefers-reduced-motion" in css, "reduced-motion handling missing"
