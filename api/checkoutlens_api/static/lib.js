// Shared pieces: building elements, talking to the API, showing a page, motion and the paper bill.
// Security rules kept here:
// - every value from the API is put on the page as text (textContent), never as HTML;
// - signing in gives an HttpOnly cookie that this code cannot read; nothing secret is stored here;
// - evidence images are fetched and shown from blob: URLs.

const STAGE_NAMES = {
  pdp: "Product page", cart: "Cart", checkout_address: "Address",
  checkout_summary: "Order summary", account: "Account",
};
const PATTERN_NAMES = {
  drip_pricing: "Drip pricing", basket_sneaking: "Basket sneaking",
  false_urgency: "Timer behaviour", confirm_shaming: "Confirm shaming",
  false_discount: "Discount claim", forced_action: "Forced action",
  subscription_trap: "Subscription trap",
};
const DECISIONS = [
  ["agree_observed", "Evidence supports it"],
  ["disagree_false_positive", "Evidence doesn't support it"],
  ["needs_more_evidence", "Needs more evidence"],
];
const DECISION_NAMES = Object.fromEntries(DECISIONS);
const DEVICE_NAMES = { desktop_1366: "Computer", mobile_390: "Phone" };
export { STAGE_NAMES, PATTERN_NAMES, DECISIONS, DECISION_NAMES, DEVICE_NAMES };
export const POLL_MS = 1500;
export const main = document.getElementById("main");
export const state = { me: null, poll: null, moved: false, waiting: null, turn: 0 };

// Pages wait for the API. If the person has moved on by the time it answers, the late page must not
// be drawn over the one they are on now: `const still = here()` first, `if (!still()) return` after.
export const here = () => { const turn = state.turn; return () => turn === state.turn; };

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  el.append(...present(children).map((c) => (c instanceof Node ? c : document.createTextNode(String(c)))));
  return el;
}

// Conditional parts are written `cond && node`; drop the false, 0 and null ones. Real numbers are
// always passed as String(n).
export const present = (nodes) => nodes.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false && n !== 0);

// ---------- motion ----------

const calmQuery = matchMedia("(prefers-reduced-motion: reduce)");
export const calm = () => calmQuery.matches;
export const EASE = "cubic-bezier(.2,.8,.2,1)";

// Plays only for people who have not asked for less motion. The element's own styles are always
// the finished state, so skipping an animation never hides anything.
export function animate(el, frames, options) {
  if (calm()) return null;
  return el.animate(frames, { easing: EASE, fill: "backwards", ...options });
}

export function countTo(el, from, to, write, ms = 700, delay = 0) {
  if (calm() || from === to) { el.textContent = write(to); return; }
  el.textContent = write(from);
  const unit = from % 100 || to % 100 ? 1 : 100;       // whole rupees stay whole on the way
  const start = performance.now() + delay;
  const tick = (now) => {
    const t = Math.min(1, Math.max(0, (now - start) / ms));
    el.textContent = write(Math.round((from + (to - from) * (1 - (1 - t) ** 3)) / unit) * unit);
    if (t < 1 && el.isConnected) requestAnimationFrame(tick); else el.textContent = write(to);
  };
  requestAnimationFrame(tick);
}

// Runs `play` once, the first time `el` is scrolled into view.
export function onSeen(el, play) {
  const io = new IntersectionObserver((seen) => {
    if (seen.some((s) => s.isIntersecting)) { io.disconnect(); play(); }
  }, { threshold: 0.35 });
  io.observe(el);
}

// ---------- showing a page ----------

let cleanUp = [], toastTimer = null;
export const beforeLeaving = (fn) => cleanUp.push(fn);
export function leave() {
  for (const fn of cleanUp) fn();
  cleanUp = [];
}

// The header takes the colour of whatever the page starts with.
export function paintBar() {
  const field = main.firstElementChild?.dataset.field || main.querySelector(".landing > [data-field]")?.dataset.field;
  if (field) document.body.dataset.field = field; else delete document.body.dataset.field;
}

let turning = null;        // the newest page change
export function show(...nodes) {
  clearTimeout(state.waiting);
  const put = () => {
    main.replaceChildren(...present(nodes));
    paintBar();
    if (state.moved) { main.focus({ preventScroll: true }); scrollTo(0, 0); }
  };
  if (state.moved && document.startViewTransition && !calm()) {
    const root = document.documentElement;
    root.classList.add("turning");
    const moving = turning = document.startViewTransition(() => { put(); state.moved = false; });
    moving.finished.finally(() => { if (turning === moving) root.classList.remove("turning"); }).catch(() => {});
    moving.ready.catch(() => {});       // a second page change simply replaces the first
    moving.finished.catch(() => {});
  } else { put(); state.moved = false; }
}

// "Loading…" appears only if the answer takes long enough to be noticed.
export function loading() {
  clearTimeout(state.waiting);
  state.waiting = setTimeout(() => main.replaceChildren(h("p", { class: "muted page" }, "Loading…")), 350);
}

export function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toastTimer);         // a second message gets its full time
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}

export function setDisclaimer(text) {
  if (text) document.getElementById("disclaimer").textContent = text;
}

// ---------- words and numbers ----------

export function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("en-IN", { day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });
}

export function dayName(iso) {
  const d = new Date(iso), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 864e5);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "long", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
}

export const day = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });

export function rupees(paise) {
  const digits = paise % 100 ? 2 : 0;
  return `${paise < 0 ? "−" : ""}₹${(Math.abs(paise) / 100).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

// "1,299.50" or "₹ 1,299" as paise, or null if it is not an amount.
export function toPaise(text) {
  const t = String(text).replace(/[₹,\s]/g, "").replace("−", "-");
  return /^-?\d{1,8}(\.\d{1,2})?$/.test(t) ? Math.round(Number(t) * 100) : null;
}

const LIST = new Intl.ListFormat("en-GB", { type: "conjunction" });
export const listed = (words) => LIST.format(words);
export const many = (n, one, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;
export const patternName = (p) => PATTERN_NAMES[p] || p;
export const stageName = (s) => STAGE_NAMES[s] || s || "—";
export const deviceName = (d) => DEVICE_NAMES[d] || d;

// ---------- the API ----------

export class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

let onSignedOut = () => {};
export const whenSignedOut = (fn) => { onSignedOut = fn; };

export async function api(path, { method = "GET", body, headers = {}, raw = false, quiet = false } = {}) {
  const res = await fetch(path, {
    method, credentials: "same-origin", cache: "no-store",
    headers: { "X-CL-Request": "1", ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) {
    if (!quiet) onSignedOut();
    throw new ApiError(401, "not signed in");
  }
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : "Something in there wasn't accepted. Check the amounts and try again.";
    } catch { /* not JSON */ }
    throw new ApiError(res.status, detail);
  }
  return raw ? res : res.json();
}

export function explainError(err) {
  if (!(err instanceof ApiError)) return "CheckoutLens isn't answering. Check that it is running, then try again.";
  switch (err.status) {
    case 404: return "Not found. It may have been deleted.";
    case 409: return err.message.startsWith("evidence") ? "This picture no longer matches its recorded hash, so it isn't shown." : err.message;
    case 410: return "This picture has expired and was deleted.";
    case 500: return "This result didn't pass its wording and evidence checks, so it isn't shown.";
    case 503: return "The database isn't answering. Start it, then reload.";
    default: return err.message || "The request was not accepted.";
  }
}

export const errorPanel = (err) => h("p", { class: "error page", role: "alert" }, explainError(err));

// ---------- the paper bill ----------

// lines: [{ label, amount, marked, tell }]. The marked ones get the highlighter. A line with `tell`
// ({ title, what, act }) can be pointed at, tapped or tabbed to, and explains itself under the bill;
// `rest` is what stands there until then.
export function paperBill({ title = "Your bill", note, lines, total, rest, heading = "p" }) {
  const tell = rest && h("div", { class: "tell", "aria-live": "polite" }, rest);
  const rows = lines.map((l) => {
    const words = [h("span", {}, l.label), h("span", {}, l.amount), l.marked && h("span", { class: "sr" }, "(added)")];
    const say = () => {
      rows.forEach((r) => r.classList.toggle("pointed", r === row));
      tell.replaceChildren(h("p", {}, h("strong", {}, l.tell.title)), h("p", {}, l.tell.what, l.tell.act && [" ", l.tell.act(row, say)]));
    };
    const row = h("li", { class: l.marked ? "paper-row marked-row" : "paper-row" },
      l.tell ? h("button", { type: "button", class: "line", onpointerenter: say, onfocus: say, onclick: say }, words) : words);
    return row;
  });
  const sum = h("span", { class: "paper-sum" }, total);
  const paper = h("div", { class: "paper" },
    h(heading, { class: "paper-title" }, title), note && h("p", { class: "paper-note" }, note),
    h("ul", {}, rows), h("p", { class: "paper-total" }, h("span", {}, "Total"), sum));
  const slot = h("div", { class: "slot" }, paper);
  slot.addEventListener("pointermove", (e) => {
    if (calm() || e.pointerType === "touch") return;
    const r = slot.getBoundingClientRect();
    paper.style.setProperty("--ry", `${((e.clientX - r.left) / r.width - 0.5) * 11}deg`);
    paper.style.setProperty("--rx", `${(0.5 - (e.clientY - r.top) / r.height) * 8}deg`);
  });
  slot.addEventListener("pointerleave", () => { paper.style.removeProperty("--ry"); paper.style.removeProperty("--rx"); });
  return { slot, paper, rows, sum, tell };
}

// The bill lying on a small pile of others.
export const pile = (bill) => h("div", { class: "pile" }, h("span", { class: "under" }), h("span", { class: "under" }), bill.slot);

// One bar cut into what was there at first and what came on top. parts: [{ paise, name, text }].
export function splitBar(parts, at = parts.length - 1) {
  const note = h("p", { class: "split-note", "aria-live": "polite" });
  const say = (i) => {
    note.replaceChildren(h("strong", {}, `${parts[i].name}. `), parts[i].text);
    buttons.forEach((b, n) => b.setAttribute("aria-pressed", String(n === i)));
  };
  const buttons = parts.map((p, i) => {
    const b = h("button", { type: "button", "aria-label": p.name, onpointerenter: () => say(i), onfocus: () => say(i), onclick: () => say(i) });
    b.style.flexGrow = String(p.paise);
    return b;
  });
  say(at);
  return h("div", {}, h("div", { class: "split-bar", role: "group", "aria-label": "What makes up the bill" }, buttons), note);
}

// The bill comes up out of the slot line by line, then the highlighter crosses the added lines.
export function printBill({ slot, paper, rows }, delay = 0) {
  if (calm()) return;
  slot.classList.add("printing");
  const steps = rows.length + 1;
  const frames = Array.from({ length: steps + 1 }, (_, i) => ({ transform: `translateY(${100 - (i / steps) * 100}%)`, easing: "cubic-bezier(.3,1.3,.5,1)" }));
  animate(paper, frames, { duration: 170 * steps + 250, delay, easing: "linear" }).finished
    .then(() => slot.classList.remove("printing")).catch(() => {});
  rows.filter((r) => r.classList.contains("marked-row")).forEach((r, i) => swipe(r, delay + 170 * steps + 350 + i * 180));
}

export function swipe(row, delay = 0, duration = 520) {
  return calm() ? null : row.animate([{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }],
    { pseudoElement: "::before", duration, delay, fill: "backwards", easing: "cubic-bezier(.6,0,.3,1)" });
}

// Buttons fill from the spot where the pointer came in, so it feels like the ink follows the hand.
addEventListener("pointerover", (e) => {
  const b = e.target.closest?.("button, .button");
  if (!b || b.contains(e.relatedTarget)) return;
  const r = b.getBoundingClientRect();
  b.style.setProperty("--x", `${e.clientX - r.left}px`);
  b.style.setProperty("--y", `${e.clientY - r.top}px`);
});
