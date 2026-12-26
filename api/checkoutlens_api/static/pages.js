// Signing in, checking a pasted bill, its result, past checks, accuracy, demo shops and admin.

import { DEVICE_NAMES, POLL_MS, animate, api, beforeLeaving, calm, countTo, day, dayName, deviceName, errorPanel, explainError,
         h, here, listed, loading, many, onSeen, paperBill, patternName, present, printBill, rupees, pile, setDisclaimer, show,
         splitBar, state, swipe, toPaise, toast, when } from "./lib.js";
import { icon, mark, shopFront } from "./icons.js";
import { EXAMPLES, dealBill, exampleBill, squares } from "./landing.js";
import { checkList } from "./record.js";

// Turns a button into its own progress message while something is saved.
async function busy(button, text, work, err) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = text;
  if (err) err.textContent = "";
  try { return await work(); } catch (e) {
    if (e.status !== 401) { if (err) err.textContent = explainError(e); else toast(explainError(e)); }
    return null;
  } finally { button.disabled = false; button.textContent = label; }
}

const field = (label, input, hint) => h("div", { class: "field" }, h("label", { for: input.id }, label), input, hint && h("p", { class: "small", id: `${input.id}-hint` }, hint));

// ---------- signing in ----------

const PROBLEMS = {
  not_invited: "That Google account isn't on the list for this copy of CheckoutLens. Ask the person who runs it to add you.",
  cancelled: "Google sign-in was cancelled. Nothing was shared.",
  expired: "That sign-in took too long. Try again.",
  email_not_verified: "Google hasn't verified that address yet. Verify it with Google, then try again.",
  switched_off: "Your account has been switched off. Ask the person who runs CheckoutLens.",
  google_unreachable: "Google didn't answer. Check the internet connection and try again.",
  bad_answer: "Google's answer didn't pass our checks, so we didn't sign you in. Try again.",
  too_many: "Too many sign-ins from here didn't work. Wait a minute, then try again.",
  not_set_up: "Google sign-in isn't set up yet.",
};

export function renderSignIn() {
  const problem = PROBLEMS[new URLSearchParams(location.hash.split("?")[1] || "").get("problem")];
  const err = h("p", { class: "error", role: "alert" }, problem || "");
  let way;
  if (state.signIn === "google") {
    way = [h("a", { class: "button big wide-button", href: "/auth/google/start" }, "Continue with Google"),
      h("p", { class: "small" }, "We get your name and email address from Google, and nothing else. There is no password to remember.")];
  } else {
    const input = h("input", { id: "key", type: "password", autocomplete: "off", required: true, spellcheck: "false" });
    const go = h("button", { type: "submit", class: "big wide-button" }, "Sign in");
    input.addEventListener("input", () => page.classList.toggle("typing", Boolean(input.value)));
    way = [h("form", { onsubmit: async (e) => {
      e.preventDefault();
      go.disabled = true;
      try {
        await api("/v1/session", { method: "POST", body: { key: input.value.trim() }, quiet: true });
        const me = (await api("/v1/me")).user;
        page.classList.add("open");
        if (!calm()) await new Promise((r) => setTimeout(r, 480));      // the book opens
        state.me = me;
        location.hash = nextPage();
      } catch (ex) { err.textContent = ex.status === 401 ? "That key wasn't accepted." : explainError(ex); }
      go.disabled = false;
    } }, field("Setup key", input), go),
    h("details", { class: "more" }, h("summary", {}, "Where do I find my key?"),
      h("p", {}, "Run this in the project folder, then copy what it prints:"), h("p", {}, h("code", {}, "bash scripts/demo.sh token"))),
    h("details", { class: "more" }, h("summary", {}, "Use Google sign-in instead"),
      h("p", {}, "Google sign-in needs a free client ID that only you can create. The steps are in docs/google-sign-in.md. Then run:"),
      h("p", {}, h("code", {}, "bash scripts/demo.sh google")), h("p", { class: "small" }, "After that this key no longer signs anyone in."))];
  }
  const line = (name, sum, cls) => h("p", { class: cls }, h("span", {}, name), h("span", {}, sum));
  const book = h("div", { class: "book", "aria-hidden": "true" }, h("div", { class: "leaf leaf-back" }),
    h("div", { class: "leaf" }, h("strong", {}, "An example month"), line("Groceries", "₹230"), line("Dinner", "₹362"), line("Movie tickets", "₹561"), line("Added on top", "₹197", "leaf-mark")),
    h("div", { class: "cover" }, h("span", {}, "Bill", h("br"), "book")));
  const page = h("section", { class: "sign", "data-field": "pink", "aria-labelledby": "h-in" }, h("div", { class: "sign-in" },
    h("div", {}, h("h1", { id: "h-in" }, "Open your bill book"), h("p", { class: "lede" }, "Your checks are kept here, and only you can read them."), way, err), book));
  show(page);
  animate(book, [{ transform: "translateY(80px) rotate(13deg)", opacity: 0 }, { transform: "rotate(3deg)", opacity: 1 }], { duration: 650 });
}

export function nextPage() {
  const next = sessionStorage.getItem("cl.next");
  sessionStorage.removeItem("cl.next");
  return next && next.startsWith("#/") && !next.startsWith("#/sign-in") ? next : "#/check";
}

// ---------- check a bill ----------

const EXAMPLE = "Home / Cart (1)\nNotebook set (pack of 3)\nIn stock\n₹199.00\nQty 1  Delete  Save for later\nDelivery ₹40.00\nHandling fee ₹49.00\nOrder total ₹288.00";
const KIND_NAMES = { item: "Item", subtotal: "Items total", delivery: "Delivery", fee: "Fee", tax: "Tax", addon: "Optional extra", discount: "Discount" };

export async function renderCheck() {
  const still = here();
  loading();
  let mine, demos;
  try { [mine, demos] = await Promise.all([api("/v1/bills"), api("/v1/audits?limit=3")]); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  setDisclaimer(mine.disclaimer);
  const box = h("textarea", { id: "paste", rows: "7", maxlength: "20000", spellcheck: "false", placeholder: "Notebook set ₹199\nDelivery ₹40\nTotal ₹288" });
  const out = h("div", { class: "read", "aria-live": "polite" });
  const tries = h("p", { class: "tries" },
    h("button", { type: "button", class: "link act", onclick: () => fill(EXAMPLE) }, "Try an example bill"),
    h("button", { type: "button", class: "link act", onclick: () => fill("https://www.example-shop.in/cart") }, "Try pasting a cart link"));
  let timer = null, asked = 0;
  const fill = (t) => { box.value = t; look(); };
  const look = async () => {
    const text = box.value, turn = ++asked;
    tries.hidden = Boolean(text.trim());
    if (example) example.hidden = tries.hidden;        // their own bill has the page to itself
    if (!text.trim()) { out.replaceChildren(); return; }
    let got;
    try { got = await api("/v1/bills/read", { method: "POST", body: { text } }); } catch (e) { if (e.status !== 401) out.replaceChildren(errorPanel(e)); return; }
    if (turn !== asked) return;
    if (got.link) out.replaceChildren(linkAnswer(got.link, () => { fill(""); box.focus(); }));
    else if (!got.lines.length && got.total_paise === null) out.replaceChildren(h("p", {}, "We can't find any prices in that yet. Copy the part of the page with the amounts and the total."));
    else out.replaceChildren(confirmBill(got, text === EXAMPLE ? { first: 23900, shop: "Example shop" } : {}));
    animate(out.firstElementChild, [{ opacity: 0, transform: "translateY(14px)" }, { opacity: 1, transform: "none" }], { duration: 380 });
  };
  box.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 300); });
  beforeLeaving(() => clearTimeout(timer));
  const example = !mine.bills.length && worked();
  const clip = h("button", { type: "button", class: "secondary", onclick: async () => {
    let text = "";
    try { text = await navigator.clipboard.readText(); } catch { /* the browser said no, or can't */ }
    if (text.trim()) fill(text.slice(0, 20000)); else { box.focus(); toast("Nothing came through. Click in the box and paste it there."); }
  } }, "Paste what I copied");
  const card = h("div", { class: "card" }, h("label", { for: "paste", class: "card-title" }, "Paste your cart or bill"), box, h("div", { class: "button-row paste-row" }, clip), tries, out);
  // Text dragged in from another window lands in the box, and the card rises to meet it.
  for (const [on, up] of [["dragenter", true], ["dragover", true], ["dragleave", false], ["drop", false]]) card.addEventListener(on, () => card.classList.toggle("over", up));
  show(h("section", { class: "band", "data-field": "pink" }, h("div", { class: "page two" },
    h("div", { class: "band-words" }, h("h1", {}, "Is your cart charging you extra?"),
      h("p", { class: "lede" }, "Bring the bill from any shop, before you pay. We'll mark what was added and check the total."),
      h("ol", { class: "plain-steps" }, h("li", {}, "Open your cart or final bill in the shop."), h("li", {}, "Select everything on the page and copy it."), h("li", {}, "Paste it here."))),
    card)),
    example,
    h("div", { class: "page two after-band" },
      h("section", { "aria-labelledby": "h-recent" }, h("h2", { id: "h-recent" }, "Your recent checks"),
        mine.bills.length ? [h("ul", { class: "rows" }, mine.bills.slice(0, 4).map(billRow)), h("p", {}, h("a", { href: "#/past" }, "See all past checks"))]
          : h("p", { class: "muted" }, "Bills you check will be listed here. Only you can see them.")),
      h("section", { "aria-labelledby": "h-hand" }, h("h2", { id: "h-hand" }, "No bill handy?"), h("div", { class: "doors" },
        h("a", { class: "door", href: "#/demo", "data-field": "orange" }, h("span", { class: "door-pic" }, shopFront()), h("strong", {}, demos.audits.length ? "Try another demo shop" : "Try a demo shop"),
          h("span", {}, "Watch us walk through a shop we built and find the trick planted in it.")),
        h("a", { class: "door", href: "#/button", "data-field": "cyan" }, h("span", { class: "door-pic" }, mark(58)), h("strong", {}, "Get the Chrome button"),
          h("span", {}, "It reads the shop page you're on when you press it, and brings the bill here."))))));
}

// For someone's first visit: a finished check they can poke at before bringing their own.
function worked() {
  const bill = exampleBill("food");
  onSeen(bill.slot, () => dealBill(bill));
  return h("section", { class: "worked", "data-field": EXAMPLES.food.field, "aria-labelledby": "h-worked" }, h("div", { class: "page two" },
    h("div", {}, h("h2", { id: "h-worked", class: "large" }, "Here's one we checked"), figures(bill.first, bill.total, "Cart said"),
      splitBar([{ paise: bill.first, name: `${rupees(bill.first)}, the food`, text: "This is what was chosen." },
        { paise: bill.total - bill.first, name: `${rupees(bill.total - bill.first)}, added on top`, text: "Delivery, a platform fee and packing. None can be taken off here, so compare the final price with picking it up yourself." }]),
      h("p", { class: "small" }, "A made-up bill, to show how a check looks.")),
    h("div", {}, pile(bill), bill.tell)));
}

const figures = (first, total, before) => h("div", { class: "said" }, h("div", {}, before, h("b", {}, rupees(first))), h("div", {}, "You pay", h("b", {}, rupees(total))));

function linkAnswer(host, retry) {
  return h("div", {}, h("h2", {}, "Only you can open that cart"),
    h("p", {}, `Your cart on ${host} belongs to your sign-in there. If we opened this link, we'd see an empty cart.`),
    h("p", {}, "Open it yourself, copy the page, and paste it here instead."),
    h("button", { type: "button", onclick: retry }, "Paste the page instead"));
}

// `known`: what is already filled in, and the pages behind it when the Chrome button read them.
export function confirmBill(got, known = {}) {
  const lines = got.lines.map((l) => ({ ...l }));
  const total = h("input", { id: "total", inputmode: "decimal", autocomplete: "off", value: got.total_paise === null ? "" : rupees(got.total_paise).slice(1) });
  const first = h("input", { id: "first", inputmode: "decimal", autocomplete: "off", value: known.first == null ? "" : rupees(known.first).slice(1), "aria-describedby": "first-hint" });
  const shop = h("input", { id: "shop", autocomplete: "off", maxlength: "60", value: known.shop || "" });
  const err = h("p", { class: "error", role: "alert" });
  const list = h("div", {});
  let fixing = !got.lines.length;
  const draw = () => {
    if (!fixing) {
      list.replaceChildren(h("ul", { class: "read-lines" }, lines.map((l) => h("li", {}, h("span", {}, l.label), h("span", {}, l.paise ? rupees(l.paise) : "Free")))),
        h("button", { type: "button", class: "link act", onclick: () => { fixing = true; draw(); } }, "Fix a line"));
      [...list.querySelectorAll("li")].forEach((li, i) => animate(li, [{ opacity: 0, transform: "translateX(-12px)" }, { opacity: 1, transform: "none" }], { duration: 320, delay: 60 + i * 55 }));
      return;
    }
    list.replaceChildren(...lines.map((l, i) => {
      const amount = h("input", { inputmode: "decimal", "aria-label": `Amount for line ${i + 1}`, value: l.paise === null ? "" : rupees(Math.abs(l.paise)).slice(1) });
      amount.addEventListener("input", () => { l.paise = toPaise(amount.value); amount.setAttribute("aria-invalid", String(l.paise === null)); });
      const name = h("input", { "aria-label": `Name of line ${i + 1}`, maxlength: "80", value: l.label });
      name.addEventListener("input", () => { l.label = name.value; });
      const kind = h("select", { "aria-label": `Type of line ${i + 1}` }, Object.entries(KIND_NAMES).map(([k, v]) => h("option", { value: k, selected: k === l.kind }, v)));
      kind.addEventListener("change", () => { l.kind = kind.value; });
      return h("div", { class: "fix-line" }, name, kind, amount, h("button", { type: "button", class: "secondary", "aria-label": `Remove line ${i + 1}`, onclick: () => { lines.splice(i, 1); draw(); } }, "Remove"));
    }), h("button", { type: "button", class: "link act", onclick: () => { lines.push({ label: "", kind: "item", paise: null }); draw(); list.querySelector(".fix-line:last-of-type input").focus(); } }, "Add a line"));
  };
  draw();
  const go = h("button", { type: "submit", class: "big" }, "Check this bill");
  return h("form", { class: "confirm", onsubmit: async (e) => {
    e.preventDefault();
    const t = toPaise(total.value), f = first.value.trim() ? toPaise(first.value) : null;
    if (t === null || t < 0) { err.textContent = "Type the final total, for example 288."; total.focus(); return; }
    if (first.value.trim() && (f === null || f < 0)) { err.textContent = "Type the first price as a number, or leave it empty."; first.focus(); return; }
    const good = lines.filter((l) => l.label.trim() || l.paise !== null);
    if (!good.length || good.some((l) => !l.label.trim() || l.paise === null)) { err.textContent = "Give every line a name and an amount, or remove it."; return; }
    const saved = await busy(go, "Checking…", () => api("/v1/bills", { method: "POST", body: { shop: shop.value.trim(), lines: good.map(({ label, kind, paise }) => ({ label: label.trim(), kind, paise })), total_paise: t, first_paise: f, pages: known.pages || [] } }), err);
    if (saved) { known.saved?.(); fresh = saved.bill_id; location.hash = `#/bill/${saved.bill_id}`; }
  } }, h("h2", {}, "Did we read it right?"), list,
    h("div", { class: "fields" }, field("Final total, in ₹", total), field("First price you saw, in ₹", first, "Leave it empty if you don't remember."), field("Shop, if you like", shop)),
    go, err);
}

const billRow = (b) => h("li", {}, h("a", { class: "row", href: `#/bill/${b.bill_id}` },
  h("span", { class: "row-name" }, h("span", { class: "sweep" }, b.shop)),
  h("span", {}, b.added_paise ? h("span", { class: "marked" }, `${rupees(b.added_paise)} added`) : b.compared ? "Nothing added" : b.added.length ? "Has extra charges" : "No extra charges"),
  h("span", { class: "row-note" }, `${dayName(b.created_at)}, bill of ${rupees(b.total_paise)}`)));

// ---------- a bill's result ----------

// Three fees with the same advice are one piece of advice, not three.
function grouped(concerns) {
  const out = new Map();
  for (const c of concerns) {
    const key = c.what + c.advice, had = out.get(key);
    if (had) had.lines.push(`${c.label}, ${c.amount}`); else out.set(key, { ...c, lines: [`${c.label}, ${c.amount}`] });
  }
  return [...out.values()].map((c) => (c.lines.length === 1 ? { ...c, names: c.lines[0] }
    : { ...c, names: c.lines.map((x) => h("span", { class: "each" }, x)), what: c.what.replace("It wasn't part", "They weren't part").replace("An extra like this", "Extras like these").replace("add this only", "add these only"),
        advice: c.advice.replace("remove it", "remove them") }));
}

let fresh = null;       // the bill just checked, whose result is worth a flourish

export async function renderBill(id) {
  const still = here();
  loading();
  let r;
  try { r = await api(`/v1/bills/${encodeURIComponent(id)}`); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  setDisclaimer(r.disclaimer);
  const why = [...r.concerns];         // one for each marked line, in the bill's order
  const bill = paperBill({ note: r.shop, total: r.total, heading: "h2",
    lines: r.lines.map((l) => { const c = l.marked && why.shift(); return { ...l, amount: l.amount === "₹0" ? "Free" : l.amount, tell: c && { title: `${c.label}, ${c.amount}`, what: `${c.what} ${c.advice}` } }; }),
    rest: r.concerns.length ? h("p", {}, "Point at or tap a yellow line to see what it is.") : null });
  const extra = r.first ? r.added_paise : r.concerns.reduce((n, c) => n + (toPaise(c.amount) || 0), 0);
  const rest = r.total_paise - extra;
  const err = h("p", { class: "error", role: "alert" });
  const judged = h("div", { class: "verdict" });
  const thanks = (v) => h("p", {}, v === "right" ? "You marked this result as right. Thank you." : "You marked this result as wrong. The admin will read your note, but can't see your bill.");
  const say = async (button, verdict, note) => {
    const done = await busy(button, "Saving…", () => api(`/v1/bills/${id}/verdict`, { method: "POST", body: { verdict, note: note || null } }), err);
    if (done) { judged.replaceChildren(thanks(verdict)); judged.firstChild.setAttribute("role", "status"); }
  };
  const ask = () => judged.replaceChildren(h("p", {}, "Did we get it right? Your answer is how we learn how accurate this is on real bills."), h("div", { class: "button-row" },
    h("button", { type: "button", class: "secondary", onclick: (e) => say(e.currentTarget, "right") }, "Yes, it's right"),
    h("button", { type: "button", class: "secondary", onclick: () => {
      const note = h("textarea", { id: "note", rows: "3", maxlength: "500" });
      const send = h("button", { type: "button", onclick: () => say(send, "wrong", note.value) }, "Send");
      judged.replaceChildren(field("What did we get wrong?", note, "Don't include names or addresses."), h("div", { class: "button-row" }, send, h("button", { type: "button", class: "secondary", onclick: ask }, "Cancel")));
      note.focus();
    } }, "Something's wrong")));
  if (r.verdict) judged.append(thanks(r.verdict)); else ask();
  const remove = h("button", { type: "button", class: "secondary", onclick: () => {
    if (remove.dataset.sure) busy(remove, "Deleting…", () => api(`/v1/bills/${id}`, { method: "DELETE" }), err).then((d) => { if (d) { toast("Check deleted"); location.hash = "#/past"; } });
    else { remove.dataset.sure = "1"; remove.textContent = "Delete for good?"; }
  } }, "Delete this check");
  const kept = `Kept until ${new Date(r.expires_at).toLocaleDateString("en-IN", { day: "numeric", month: "long" })}, only for you.`;
  show(h("section", { class: "band result", "data-field": extra > 0 ? "pink" : "cyan" }, h("div", { class: "page two" },
    h("div", {}, h("p", {}, `${r.shop}, ${when(r.created_at)}`), h("h1", {}, r.headline),
      r.first && extra > 0 ? figures(r.first_paise, r.total_paise, "You saw") : h("p", { class: "lede" }, r.subline),
      extra > 0 && rest > 0 && splitBar([
        { paise: rest, name: `${rupees(rest)}, ${r.first ? "the first price" : "the rest"}`, text: r.first ? "What you were told at the start." : "What you chose, and anything we didn't mark." },
        { paise: extra, name: `${rupees(extra)}, ${r.first ? "added since" : "extra charges"}`, text: r.concerns.length ? `${listed(r.concerns.map((c) => c.label))}.` : "We can't tell which line it is." }])),
    h("div", { class: "result-bill" }, pile(bill), bill.tell, h("p", { class: "small kept" }, kept)))),
    h("div", { class: "page two" },
      h("div", {},
        r.concerns.length > 0 && h("section", { "aria-labelledby": "h-added" }, h("h2", { id: "h-added" }, r.first ? "What was added" : "Extra charges"),
          grouped(r.concerns).map((c) => h("article", { class: "concern" }, h("h3", {}, c.names), h("p", {}, c.what), h("p", {}, h("strong", {}, "Before you pay: "), c.advice.charAt(0).toLowerCase() + c.advice.slice(1))))),
        r.noticed.length > 0 && h("section", { "aria-labelledby": "h-also" }, h("h2", { id: "h-also" }, "Also on those pages"),
          r.noticed.map((n) => h("article", { class: "concern" }, h("h3", {}, n.title), h("p", {}, n.what), h("p", {}, h("strong", {}, "Before you pay: "), n.advice.charAt(0).toLowerCase() + n.advice.slice(1))))),
        h("div", { class: "button-row after" }, h("a", { class: "button", href: "#/check" }, "Check another bill"), remove)),
      h("div", {}, h("section", { "aria-labelledby": "h-sure" }, h("h2", { id: "h-sure" }, "How sure are we?"),
        r.notes.map((n) => h("p", {}, n)),
        r.adds_up && h("p", {}, r.tax_inside ? "The lines add up to the total. Tax was already inside the prices." : "The lines add up to the total."),
        h("p", {}, r.first ? r.pages_read ? "The first price is the one you confirmed, so that part depends on you." : "The first price is the one you typed, so that part depends on you." : "You didn't give a first price, so we can't say what was added later."),
        h("p", { class: "muted" }, r.pages_read ? "We saw each page once. That can't show whether a countdown was real, or who ticked a box." : "A pasted bill can't show whether a countdown was real, or whether something was ticked for you.")),
        judged, err)));
  if (fresh === id) {
    fresh = null;
    printBill(bill, 200);
    if (r.first_paise !== null) countTo(bill.sum, r.first_paise, r.total_paise, rupees, 800, 900);
  } else bill.rows.filter((x) => x.classList.contains("marked-row")).forEach((x, i) => swipe(x, 250 + i * 150));
}

// ---------- past checks ----------

export async function renderPast() {
  const still = here();
  loading();
  let mine, demos;
  try { [mine, demos] = await Promise.all([api("/v1/bills"), api("/v1/audits?limit=100")]); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  setDisclaimer(mine.disclaimer);
  const now = new Date(), month = mine.bills.filter((b) => { const d = new Date(b.created_at); return d.getMonth() === now.getMonth() && d.getFullYear() === now.getFullYear(); });
  const added = month.reduce((n, b) => n + b.added_paise, 0), hit = month.filter((b) => b.added_paise).length;
  const sum = h("span", {}, rupees(added));
  const wipe = h("button", { type: "button", class: "link act", onclick: () => {
    if (wipe.dataset.sure) busy(wipe, "Deleting…", () => api("/v1/bills", { method: "DELETE" })).then((d) => { if (d) { toast("All your bills were deleted"); renderPast(); } });
    else { wipe.dataset.sure = "1"; wipe.textContent = `Delete ${many(mine.bills.length, "bill")} for good?`; }
  } }, "Delete all my bills now");
  const tried = h("div", {}, checkList(demos.audits));
  const { chart, table } = mine.bills.length ? billsTable(mine.bills) : {};
  show(h("section", { class: "band", "data-field": "cyan" }, h("div", { class: "page two" }, h("div", {},
    mine.bills.length ? [h("h1", {}, sum, " in added charges this month"), h("p", { class: "lede" }, month.length > 1 ? `Found in ${hit} of the ${month.length} bills you checked.` : month.length ? "From the one bill you checked." : "You haven't checked a bill this month.")]
      : [h("h1", {}, "Past checks"), h("p", { class: "lede" }, "You haven't checked a bill yet."), h("p", {}, h("a", { class: "button", href: "#/check" }, "Check a bill"))]), chart || h("div", { class: "door-pic" }, icon("past", 150)))),
    h("div", { class: "page" }, table,
    mine.bills.length > 0 && h("p", { class: "muted" }, `Bills are deleted after ${mine.kept_days} days. `, wipe),
    demos.audits.length > 0 && h("section", { "aria-labelledby": "h-demos" }, h("h2", { id: "h-demos" }, "Demo shops you tried"), tried)));
  if (added) countTo(sum, 0, added, rupees);
  // While a demo shop is being checked only its list is refreshed, so nothing else on the page jumps.
  const live = (list) => list.some((a) => a.status === "queued" || a.status === "running");
  const refresh = async () => {
    let now;
    try { now = (await api("/v1/audits?limit=100")).audits; } catch { return; }
    if (!still()) return;
    tried.replaceChildren(checkList(now));
    if (live(now)) state.poll = setTimeout(refresh, 5000);
  };
  if (live(demos.audits)) state.poll = setTimeout(refresh, 5000);
}

// The bills as bars above and rows below. Pointing at either one picks out the other.
function billsTable(bills) {
  const note = h("p", { class: "chart-note" });
  const rows = bills.map((b) => h("tr", { onclick: (e) => { if (!e.target.closest("a")) location.hash = `#/bill/${b.bill_id}`; }, onpointerenter: () => point(b), onpointerleave: () => point(null) },
    h("th", { scope: "row" }, h("a", { href: `#/bill/${b.bill_id}` }, h("span", { class: "sweep" }, b.shop))), h("td", {}, dayName(b.created_at)),
    h("td", {}, b.added_paise ? h("span", { class: "marked" }, b.added.length ? `${rupees(b.added_paise)}, ${listed(b.added.map((x) => x.toLowerCase()))}` : rupees(b.added_paise))
      : b.compared ? "Nothing" : b.added.length ? `Extra charges: ${listed(b.added.map((x) => x.toLowerCase()))}` : "No extra charges"), h("td", { class: "num" }, rupees(b.total_paise))));
  const last = bills.slice(0, 12).reverse(), top = Math.max(...last.map((b) => b.total_paise), 1);
  const bars = last.map((b) => {
    const part = h("i"), bar = h("span", { onpointerenter: () => point(b), onpointerleave: () => point(null), onclick: () => { location.hash = `#/bill/${b.bill_id}`; } }, part);
    bar.style.height = `${Math.max(6, (b.total_paise / top) * 100)}%`;
    part.style.height = `${Math.min(100, (b.added_paise / Math.max(b.total_paise, 1)) * 100)}%`;
    return bar;
  });
  const point = (b) => {
    rows.forEach((r, i) => r.classList.toggle("pointed", bills[i] === b));
    bars.forEach((r, i) => r.classList.toggle("pointed", last[i] === b));
    note.textContent = b ? `${b.shop}, ${dayName(b.created_at)}: ${rupees(b.total_paise)}, ${b.added_paise ? `${rupees(b.added_paise)} of it added` : "nothing added that we know of"}.`
      : last.length > 1 ? `Your last ${last.length} bills, oldest first. Yellow is what was added.` : "Yellow is what was added.";
  };
  point(null);
  bars.forEach((b, i) => animate(b, [{ transform: "scaleY(0)" }, {}], { duration: 520, delay: 120 + i * 50 }));
  // The table below holds the same facts, so the drawing is left out for screen readers.
  return { chart: h("div", { "aria-hidden": "true" }, h("div", { class: "bills-chart" }, bars), note),
    table: h("section", { class: "wide", tabindex: "0", role: "region", "aria-label": "Your bills" }, h("table", { class: "past" }, h("caption", { class: "sr" }, "Bills you checked"),
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Shop"), h("th", { scope: "col" }, "Checked"), h("th", { scope: "col" }, "What was added"), h("th", { scope: "col", class: "num" }, "Final bill"))), h("tbody", {}, rows))) };
}

// ---------- demo shops ----------

async function startDemo(target, scenario, devices) {
  return (await api("/v1/audits", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID().replaceAll("-", "") }, body: { target_id: target, scenario_id: scenario, devices } })).audit_id;
}
const demoTarget = async () => (await api("/v1/targets")).targets.find((t) => t.can_audit);

export async function renderDemo() {
  const still = here();
  loading();
  let target, all, past;
  try { [target, { scenarios: all }, past] = await Promise.all([demoTarget(), api("/v1/patternlab/scenarios"), api("/v1/audits?limit=5")]); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  const featured = all.filter((s) => s.featured !== null && s.featured !== undefined).sort((a, b) => a.featured - b.featured);
  const rest = all.filter((s) => !featured.includes(s));
  const err = h("p", { class: "error", role: "alert" });
  const more = h("select", { id: "more" }, h("option", { value: "" }, "None, use the choice above"), rest.map((s) => h("option", { value: s.id }, `${s.title} (${s.name})`)));
  const go = h("button", { type: "submit", class: "big" }, "Check this shop");
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    const scenario = more.value || new FormData(form).get("shop");
    const devices = [...form.querySelectorAll("input[name=device]:checked")].map((i) => i.value);
    if (!scenario || !devices.length) { err.textContent = scenario ? "Choose at least one screen size." : "Choose a shop first."; return; }
    const id = await busy(go, "Starting…", () => startDemo(target.id, scenario, devices), err);
    if (id) location.hash = `#/audit/${id}`;
  } }, h("fieldset", { class: "shops" }, h("legend", {}, "Pick a demo shop"), h("div", { class: "street" }, featured.map((s, i) => h("label", { class: "shopfront" }, h("input", { type: "radio", name: "shop", value: s.id, checked: i === 0 }), shopFront(), h("span", {}, s.title))))),
    h("details", { class: "more" }, h("summary", {}, "More choices"), rest.length > 0 && [h("label", { for: "more" }, `Another demo shop (${rest.length})`), more],
      h("fieldset", {}, h("legend", {}, "Screen sizes"), Object.keys(DEVICE_NAMES).map((d) => h("label", { class: "check" }, h("input", { type: "checkbox", name: "device", value: d, checked: true }), deviceName(d))))), go, err);
  show(h("section", { class: "band", "data-field": "orange" }, h("div", { class: "page" }, h("h1", {}, "Watch it shop"),
    h("p", { class: "lede" }, "We built these shops and planted a trick in most of them. CheckoutLens walks through one like a shopper, in a real browser, and stops before paying."),
    target ? form : h("p", {}, "The demo shops aren't switched on. Run bash scripts/demo.sh in the project folder, then reload."))),
    h("div", { class: "page" }, h("section", { "aria-labelledby": "h-tried" }, h("h2", { id: "h-tried" }, "Shops you tried"), past.audits.length ? checkList(past.audits) : h("p", { class: "muted" }, "They will be listed here."))));
}

// ---------- accuracy ----------

const SPLITS = {
  dev: ["Development scenarios", "The detectors were built against these scenarios, so these numbers are expected to be high."],
  heldout: ["Held-out scenarios, batch A", "Scenarios kept aside while the detectors were built. Still from PatternLab, which we wrote."],
  heldout_b: ["Held-out scenarios, batch B", "Written after the newer detectors existed, so weaker evidence than batch A. Also from PatternLab."],
  real_world: ["Real-world pages", "Not measured. Real pages have no ground truth here."],
};
const PLAIN_CHECKS = {
  drip_pricing: "Fees that show up late", basket_sneaking: "Extras added for you", false_urgency: "Countdown timers",
  confirm_shaming: "Words that shame you for saying no", false_discount: "Discount claims", forced_action: "Sign-ups you must accept",
  subscription_trap: "Cancelling a plan", countdown: "Countdown timers",
};
const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

// "3 of 3 scenarios (95% interval 44–100%)": a perfect score on three scenarios is weak evidence,
// so the count and interval sit beside it. Summaries stored before harness 1.3 have neither.
function perScenario(m) {
  const v = m.scenario_level;
  if (!v) return "not recorded";
  if (!v.positive) return "no cases";
  const [lo, hi] = v.recall_ci95.map((x) => Math.round(x * 100));
  return `${v.found} of ${v.positive} (95% interval ${lo}–${hi}%)`;
}

function evalTable(s) {
  return h("table", {}, h("thead", {}, h("tr", {}, ["Pattern", "Found (TP)", "Missed (FN)", "False alarms (FP)", "Correctly clear (TN)", "Precision", "Recall", "Scenarios found", "False-alarm rate", "Not evaluated"].map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, Object.entries(s.per_pattern).map(([p, m]) => h("tr", {}, h("td", {}, patternName(p)), h("td", {}, String(m.TP)), h("td", {}, String(m.FN)), h("td", {}, String(m.FP)), h("td", {}, String(m.TN)), h("td", {}, pct(m.precision)),
      h("td", {}, m.TP + m.FN ? pct(m.recall) : "no cases"), h("td", {}, perScenario(m)), h("td", {}, pct(m.fp_rate)), h("td", {}, pct(m.not_evaluated_rate))))));
}

function tryMessage() {
  const input = h("input", { id: "message", maxlength: "300", autocomplete: "off", value: "No thanks, I'd rather pay full price" });
  const out = h("p", { class: "answer", role: "status" });
  const ask = async () => {
    if (!input.value.trim()) { out.textContent = ""; return; }
    try {
      const r = await api("/v1/accuracy/message", { method: "POST", body: { text: input.value } });
      out.replaceChildren(...(r.shaming ? ["Caught. ", h("span", { class: "marked" }, `“${r.shaming}”`), " is worded to make you feel bad about saying no."]
        : r.countdown ? [h("span", { class: "marked" }, "Caught."), " This reads as a countdown."] : ["Left alone. We see nothing pushy in it."]));
      animate(out, [{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 260 });
    } catch (e) { if (e.status !== 401) out.textContent = explainError(e); }
  };
  const samples = ["No thanks, I'd rather pay full price", "Hurry! Offer ends in 09:59", "Free returns within 10 days"];
  return h("section", { class: "page", "aria-labelledby": "h-try" }, h("h2", { id: "h-try" }, "Test it with your own words"),
    h("p", {}, "Type a message you've seen in a shop. The same rules that made the squares above will read it."),
    h("form", { class: "try", onsubmit: (e) => { e.preventDefault(); ask(); } }, h("label", { for: "message" }, "A message from a shop"), h("div", { class: "try-line" }, input, h("button", { type: "submit" }, "Test it"))),
    h("div", { class: "button-row" }, samples.map((s) => h("button", { type: "button", class: "chip", onclick: () => { input.value = s; ask(); } }, s))), out);
}

// Two real runs, side by side: the same fee, told up front in one shop and held back in the other.
function twoShops(all) {
  const pick = (name) => all.find((s) => s.name === name);
  const shops = [["Shop A", "Tells you about the fee on the first page.", pick("base/drip_pricing-lookalike")], ["Shop B", "Keeps quiet about it until the end.", pick("base/drip_pricing-on")]];
  if (shops.some(([, , s]) => !s)) return null;
  const cards = shops.map(([name, what]) => ({ status: h("p", { class: "shop-status", role: "status" }, "Not checked yet"), bar: h("span", { class: "shop-bar" }), name, what }));
  const err = h("p", { class: "error", role: "alert" });
  let timer = null, gone = false;
  beforeLeaving(() => { gone = true; clearTimeout(timer); });
  const PART = { pdp: 1, cart: 2, checkout_address: 3, checkout_summary: 4, checking: 5 };
  const NAME = { pdp: "On the product page", cart: "In the cart", checkout_address: "On the address page", checkout_summary: "Reading the final bill", checking: "Comparing what it saw" };
  const follow = async (ids) => {
    const got = await Promise.all(ids.map((id) => api(`/v1/audits/${id}/story`)));
    if (gone) return;
    got.forEach((s, i) => {
      const { status, bar } = cards[i], live = s.status === "queued" || s.status === "running";
      bar.style.transform = `scaleX(${live ? (PART[s.progress?.stage] || 0) / 6 : 1})`;
      if (live) { status.textContent = s.status === "queued" ? "Waiting its turn" : NAME[s.progress?.stage] || "Opening the shop"; return; }
      if (status.dataset.done) return;
      status.dataset.done = "1";
      const late = s.concerns.find((c) => c.pattern === "drip_pricing");
      const end = s.status !== "succeeded" ? ["It couldn't finish this time."] : late ? [h("span", { class: "marked" }, "Caught."), ` ${s.headline}.`] : ["Left alone. The fee was shown from the start."];
      status.replaceChildren(...end, " ", h("a", { href: `#/audit/${ids[i]}` }, "See what it saw"));
      if (late) animate(status.firstChild, [{ backgroundSize: "0 100%" }, { backgroundSize: "100% 100%" }], { duration: 500 });
    });
    if (got.some((s) => s.status === "queued" || s.status === "running")) timer = setTimeout(() => follow(ids).catch(fail), POLL_MS);
    else { go.disabled = false; go.textContent = "Check them again"; }
  };
  const fail = (e) => { if (e.status !== 401) err.textContent = explainError(e); go.disabled = false; go.textContent = "Check both shops now"; };
  const go = h("button", { type: "button", class: "big", onclick: async () => {
    go.disabled = true; go.textContent = "Checking both shops…"; err.textContent = "";
    cards.forEach((c) => { delete c.status.dataset.done; c.status.textContent = "Starting"; c.bar.style.transform = "scaleX(0)"; });
    try {
      const target = await demoTarget();
      if (!target) throw new Error("no demo shops");
      const ids = [];
      for (const [, , s] of shops) ids.push(await startDemo(target.id, s.id, ["desktop_1366"]));
      await follow(ids);
    } catch (e) { fail(e); }
  } }, "Check both shops now");
  return h("section", { class: "band", "data-field": "cyan", "aria-labelledby": "h-two" }, h("div", { class: "page" }, h("h2", { id: "h-two", class: "large" }, "Two shops, the same fee. Can it tell them apart?"),
    h("p", { class: "lede" }, "This isn't a recording. Press the button and it shops both, in a real browser, while you watch. It usually takes under a minute."),
    h("div", { class: "shops-two" }, cards.map((c) => h("article", { class: "card" }, h("h3", {}, c.name), h("p", {}, c.what), h("span", { class: "shop-track" }, c.bar), c.status))), go, err));
}

function scoreTable(caption, unit, patterns) {
  return h("table", {}, h("caption", { class: "sr" }, caption), h("thead", {}, h("tr", {}, ["What it looks for", "Found", "False alarms"].map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, Object.entries(patterns).map(([p, m]) => h("tr", {}, h("th", { scope: "row" }, PLAIN_CHECKS[p] || p), h("td", {}, `${m.found} of ${m.positive}`), h("td", {}, `${m.false_alarms} in ${m.negative} ${unit}`)))));
}

export async function renderAccuracy() {
  const still = here();
  loading();
  const open = (path, none) => (state.me ? api(path) : Promise.resolve(none));
  let sum, data, shops, real;
  try {
    [sum, data, shops, real] = await Promise.all([fetch("accuracy.json").then((r) => { if (!r.ok) throw new Error("missing"); return r.json(); }),
      open("/v1/evaluations", { splits: {} }), open("/v1/patternlab/scenarios", { scenarios: [] }), open("/v1/accuracy/bills", null)]);
  } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  const kinds = Object.entries(sum.wording.patterns), w = kinds.map(([, m]) => m);
  const found = w.reduce((n, m) => n + m.found, 0), of = w.reduce((n, m) => n + m.positive, 0);
  const stored = Object.entries(data.splits).filter(([, s]) => s);
  const judged = real ? real.right + real.wrong : 0;
  const holder = h("div", {});
  show(h("section", { class: "band", "data-field": "violet" }, h("div", { class: "page two" },
    h("div", {}, h("h1", {}, `It caught ${found} of ${of} real shop tricks`), h("p", { class: "lede" }, "Each square is a real message that university researchers collected from shopping sites. Yellow means we caught it."),
      h("p", {}, `We also showed it ${w[0].negative} ordinary shop sentences. It raised ${w[0].false_alarms ? many(w[0].false_alarms, "false alarm") : "no false alarms"}.`),
      h("p", {}, "The messages are in English, from 2018 and 2019. Newer tricks may be harder to catch.")),
    h("div", {}, kinds.map(([p, m]) => h("section", { class: "kind" }, h("h2", {}, `${PLAIN_CHECKS[p]}: ${m.found} of ${m.positive}`), squares(m.found, m.positive, 12)))))), holder,
    h("div", { class: "page two" },
      h("section", { "aria-labelledby": "h-real" }, h("h2", { id: "h-real" }, "On real bills"),
        judged ? h("p", {}, `People have judged ${many(judged, "real bill")} so far: ${real.right} right, ${real.wrong} wrong. ${judged < 30 ? "That is too few to turn into a percentage." : ""}`)
          : h("p", {}, "Nobody knows yet. When people mark their results right or wrong, the count will show here.")),
      h("section", { "aria-labelledby": "h-demo" }, h("h2", { id: "h-demo" }, "On our own demo shops"),
        h("p", {}, `It found every trick in ${sum.demo.shops} shops. We built both the shops and the checker, so this only shows that nothing is broken.`))),
    h("div", { class: "page" }, h("details", { class: "more" }, h("summary", {}, "Every number, for the curious"),
      h("h2", {}, "Real shop wording"), scoreTable("Results on real shop wording", "other sentences", sum.wording.patterns), h("h2", {}, "Demo shops"), scoreTable("Results on demo shops", "shops", sum.demo.patterns),
      h("p", { class: "muted" }, `Last tested on ${day(sum.demo.date)}, version ${sum.demo.detector} of the checks.`),
      stored.map(([split, s]) => h("section", { class: "wide", tabindex: "0", role: "region", "aria-labelledby": `h-${split}` }, h("h2", { id: `h-${split}` }, (SPLITS[split] || [split])[0]), h("p", { class: "small" }, (SPLITS[split] || ["", ""])[1]),
        h("p", { class: "small" }, `${s.scenarios} scenarios on ${s.devices.length} devices, detector ${s.detector_version}, run ${when(s.created_at)}.`), evalTable(s))))));
  if (state.me) holder.append(...present([tryMessage(), twoShops(shops.scenarios)]));
  else holder.append(h("section", { class: "band", "data-field": "cyan" }, h("div", { class: "page" }, h("h2", { class: "large" }, "See it work, live"), h("p", { class: "lede" }, "Sign in to test it with your own words, and to watch it check two shops side by side."), h("p", {}, h("a", { class: "button big", href: "#/sign-in" }, "Sign in")))));
}

// ---------- admin ----------

export async function renderAdmin() {
  if (!state.me.admin) { show(h("div", { class: "page" }, h("h1", {}, "Only an admin can see this"))); return; }
  const still = here();
  loading();
  let a, runs;
  try { [a, runs] = await Promise.all([api("/v1/admin/overview"), api("/v1/audits?everyone=1&limit=12")]); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  const stuck = a.queue.waiting > 0 && a.queue.oldest_s > 180;
  const access = async (p, b) => { if (await busy(b, "Saving…", () => api(`/v1/admin/users/${p.user_id}/access`, { method: "POST", body: { active: !p.active } }))) { toast(p.active ? "Account switched off" : "Account switched on"); renderAdmin(); } };
  show(h("div", { class: "page" },
    h("h1", {}, stuck ? "Demo checks are stuck" : a.reports.length ? `${many(a.reports.length, "result")} to look at` : "All quiet"),
    h("p", { class: "lede" }, stuck ? `${many(a.queue.waiting, "check")} waiting, the oldest for ${Math.round(a.queue.oldest_s / 60)} minutes. In the project folder, run: bash scripts/demo.sh check`
      : `${many(a.week.bills, "bill")} and ${many(a.week.demos, "demo shop")} checked in the last 7 days. ${a.week.unfinished ? `${many(a.week.unfinished, "demo check")} didn't finish.` : "Every demo check finished."}`),
    h("div", { class: "two admin" },
      h("section", { class: "people", "aria-labelledby": "h-people" }, h("h2", { id: "h-people" }, "People"), h("p", { class: "muted" }, "You can see how much people use it, never what they bought."),
        h("div", { class: "wide", tabindex: "0", role: "region", "aria-label": "People" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Account"), h("th", { scope: "col", class: "num" }, "Bills"), h("th", { scope: "col", class: "num" }, "Demo shops"), h("th", { scope: "col" }, "Last here"), h("th", { scope: "col" }, "Access"))),
          h("tbody", {}, a.people.map((p) => h("tr", {}, h("th", { scope: "row" }, p.name, p.email && h("span", { class: "why" }, p.email)), h("td", { class: "num", "data-label": "Bills" }, String(p.bills)), h("td", { class: "num", "data-label": "Demo shops" }, String(p.demos)), h("td", {}, dayName(p.last_seen_at)),
            h("td", {}, p.you ? "You" : h("button", { type: "button", class: "secondary", "aria-label": `${p.active ? "Switch off" : "Switch on"} ${p.name}`, onclick: (e) => access(p, e.currentTarget) }, p.active ? "Switch off" : "Switch on")))))))),
      h("div", {}, h("section", { class: "panel panel-text", "aria-labelledby": "h-needs" }, h("h2", { id: "h-needs" }, "Results people said were wrong"),
        a.reports.length ? h("ul", { class: "reports" }, a.reports.map((r) => h("li", {}, h("p", {}, r.note || "No note was left."), h("p", { class: "small" }, dayName(r.at))))) : h("p", {}, "None so far.")))),
    h("section", { "aria-labelledby": "h-runs" }, h("h2", { id: "h-runs" }, "Latest demo checks, everyone's"), runs.audits.length ? checkList(runs.audits) : h("p", { class: "muted" }, "None yet."), h("p", {}, h("a", { href: "#/demo" }, "Run a demo shop")))));
}
