// CheckoutLens. No dependencies, no build step. This file decides which page to show.

import { renderButton, renderFromButton } from "./button.js";
import { icon, mark } from "./icons.js";
import { api, calm, h, leave, main, show, state, toast, whenSignedOut } from "./lib.js";
import { renderLanding } from "./landing.js";
import { renderAccuracy, renderAdmin, renderBill, renderCheck, renderDemo, renderPast, nextPage, renderSignIn } from "./pages.js";
import { closeDrawer, drawerOpen, renderAudit, renderRecord, setReload } from "./record.js";

const nav = document.getElementById("nav");
const OPEN = { "": renderLanding, "sign-in": renderSignIn, accuracy: renderAccuracy, button: renderButton };   // no account needed
const OWN = { check: renderCheck, past: renderPast, demo: renderDemo, admin: renderAdmin, "from-button": renderFromButton };
const TITLES = { "": "", "sign-in": "Sign in", accuracy: "How accurate is it?", check: "Check a bill", past: "Past checks", demo: "Demo shops", admin: "Admin", button: "The Chrome button", "from-button": "Your bill", bill: "Your result", audit: "Demo shop result" };

function drawNav(page) {
  const inside = { bill: "past", audit: "demo", button: "check", "from-button": "check" }[page];    // the tab a page belongs to
  const link = (name, text, pic) => h("a", { href: `#/${name}`, "aria-current": page === name ? "page" : inside === name ? "true" : null }, pic && icon(pic), h("span", {}, text));
  const dark = document.documentElement.dataset.theme === "dark";
  nav.replaceChildren(
    h("div", { class: "tabs" }, ...(state.me ? [link("check", "Check a bill", "bill"), link("past", "Past checks", "past"), link("demo", "Demo shops", "shop")] : []),
      link("accuracy", "Accuracy", "accuracy"), ...(state.me?.admin ? [link("admin", "Admin", "admin")] : [])),
    h("div", { class: "tools" },
      h("button", { type: "button", class: "tool", id: "theme", "aria-label": dark ? "Use the light theme" : "Use the dark theme", onclick: switchTheme }, icon(dark ? "sun" : "moon")),
      state.me ? h("button", { type: "button", class: "tool", id: "sign-out", "aria-label": "Sign out", title: `Sign out ${state.me.name}`, onclick: signOut }, icon("out")) : link("sign-in", "Sign in")));
  document.body.classList.toggle("signed-in", Boolean(state.me));
  document.getElementById("brand").setAttribute("href", state.me ? "#/check" : "#/");
}

// The new theme spreads out from the button that was pressed.
let spreading = null;      // the newest change; an older one that was cut short must not end it
function switchTheme(e) {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  const r = e.currentTarget.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const put = () => {
    document.documentElement.dataset.theme = next;
    document.querySelector("meta[name=theme-color]").content = next === "dark" ? "#0d0b0c" : "#ffffff";
    try { localStorage.setItem("cl.theme", next); } catch { /* storage switched off */ }
    drawNav(pageOf());
    document.getElementById("theme").focus({ preventScroll: true });
  };
  if (calm() || !document.startViewTransition) { put(); return; }
  document.documentElement.classList.add("theming");
  const t = document.startViewTransition(put);
  t.ready.then(() => document.documentElement.animate(
    { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y))}px at ${x}px ${y}px)`] },
    { duration: 520, easing: "cubic-bezier(.6,0,.2,1)", pseudoElement: "::view-transition-new(root)" })).catch(() => {});
  spreading = t;
  t.finished.finally(() => { if (spreading === t) { spreading = null; document.documentElement.classList.remove("theming"); } }).catch(() => {});
}

// The spreading theme covers the whole page, and the browser gives it every press. So a press then
// ends the spread at once and goes to what is under it.
addEventListener("click", async (e) => {
  if (!spreading || e.target !== document.documentElement) return;
  const { clientX: x, clientY: y } = e;
  spreading.skipTransition();
  await spreading.finished.catch(() => {});
  const under = document.elementFromPoint(x, y)?.closest("a, button, input, select, textarea, summary, label");
  if (under) { under.focus({ preventScroll: true }); under.click(); }
}, true);

async function signOut() {
  try { await api("/v1/session", { method: "DELETE" }); } catch { /* already signed out */ }
  state.me = null;
  location.hash = "#/";
  toast("Signed out");
}

const pageOf = () => (location.hash.replace(/^#\//, "").split(/[/?]/)[0] || "").replace("#", "");

function route() {
  clearTimeout(state.poll);
  state.turn += 1;
  const page = pageOf();
  const uuid = location.hash.match(/^#\/(bill|audit)\/([0-9a-f-]{36})(\/record)?$/i);
  if (uuid && uuid[3] && drawerOpen()) { state.poll = setTimeout(route, 1500); return; }
  closeDrawer();
  leave();
  const known = page in OPEN || page in OWN || uuid;
  if (!known) { location.replace(state.me ? "#/check" : "#/"); return; }
  if (!(page in OPEN) && !state.me) { sessionStorage.setItem("cl.next", location.hash); location.replace("#/sign-in"); return; }
  if (page === "sign-in" && state.me) { location.replace("#/check"); return; }
  document.body.dataset.page = page || "landing";
  document.title = TITLES[page] ? `${TITLES[page]}, CheckoutLens` : "CheckoutLens";
  drawNav(page);
  if (uuid) (uuid[1] === "bill" ? renderBill : uuid[3] ? renderRecord : renderAudit)(uuid[2]);
  else (OPEN[page] || OWN[page])();
}

whenSignedOut(() => {
  if (!state.me) return;
  state.me = null;
  sessionStorage.setItem("cl.next", location.hash);
  toast("You were signed out. Sign in again to carry on.");
  location.hash = "#/sign-in";
});
setReload(route);
document.getElementById("brand").prepend(mark());
document.getElementById("skip").addEventListener("click", (e) => { e.preventDefault(); main.focus(); });
addEventListener("hashchange", () => { state.moved = true; route(); });

try {
  const hello = await api("/v1/me", { quiet: true });
  state.me = hello.user;
  state.signIn = hello.sign_in;
  // Google sends people back to the check page; carry on to the page they first asked for.
  if (state.me && pageOf() === "check") { const next = nextPage(); if (next !== "#/check") history.replaceState(null, "", next); }
  route();
} catch {
  show(h("div", { class: "page" }, h("h1", {}, "CheckoutLens isn't answering"), h("p", {}, "Start it, then reload this page.")));
}
