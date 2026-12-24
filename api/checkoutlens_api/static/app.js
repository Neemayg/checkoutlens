// CheckoutLens. No dependencies, no build step. This file decides which page to show.

import { api, calm, h, leave, main, show, state, toast, whenSignedOut } from "./lib.js";
import { renderLanding } from "./landing.js";
import { renderAccuracy, renderAdmin, renderBill, renderCheck, renderDemo, renderPast, renderSignIn } from "./pages.js";
import { closeDrawer, drawerOpen, renderAudit, renderRecord, setReload } from "./record.js";

const nav = document.getElementById("nav");
const OPEN = { "": renderLanding, "sign-in": renderSignIn, accuracy: renderAccuracy };   // no account needed
const OWN = { check: renderCheck, past: renderPast, demo: renderDemo, admin: renderAdmin };
const TITLES = { "": "", "sign-in": "Sign in", accuracy: "How accurate is it?", check: "Check a bill", past: "Past checks", demo: "Demo shops", admin: "Admin", bill: "Your result", audit: "Demo shop result" };

function drawNav(page) {
  const link = (name, text) => h("a", { href: `#/${name}`, "aria-current": page === name ? "page" : null }, text);
  const dark = document.documentElement.dataset.theme === "dark";
  nav.replaceChildren(
    ...(state.me ? [link("check", "Check a bill"), link("past", "Past checks")] : []),
    link("accuracy", "How accurate is it?"),
    ...(state.me?.admin ? [link("admin", "Admin")] : []),
    h("button", { type: "button", class: "link", id: "theme", onclick: switchTheme }, dark ? "Light" : "Dark"),
    state.me ? h("button", { type: "button", class: "link", id: "sign-out", onclick: signOut }, "Sign out") : link("sign-in", "Sign in"));
  document.getElementById("brand").setAttribute("href", state.me ? "#/check" : "#/");
}

// The new theme spreads out from the button that was pressed.
function switchTheme(e) {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  const r = e.currentTarget.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const put = () => {
    document.documentElement.dataset.theme = next;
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
  t.finished.finally(() => document.documentElement.classList.remove("theming")).catch(() => {});
}

async function signOut() {
  try { await api("/v1/session", { method: "DELETE" }); } catch { /* already signed out */ }
  state.me = null;
  location.hash = "#/";
  toast("Signed out");
}

const pageOf = () => (location.hash.replace(/^#\//, "").split(/[/?]/)[0] || "").replace("#", "");

function route() {
  clearTimeout(state.poll);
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
document.getElementById("skip").addEventListener("click", (e) => { e.preventDefault(); main.focus(); });
addEventListener("hashchange", () => { state.moved = true; route(); });

try {
  const hello = await api("/v1/me", { quiet: true });
  state.me = hello.user;
  state.signIn = hello.sign_in;
  route();
} catch {
  show(h("div", { class: "page" }, h("h1", {}, "CheckoutLens isn't answering"), h("p", {}, "Start it, then reload this page.")));
}
