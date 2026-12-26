// The front page: a six-second opening film that settles into the page itself, then how it works.
// The film is played on the page's real bill and headline, so skipping it just means arriving.

import { icon, mark } from "./icons.js";
import { EASE, animate, beforeLeaving, calm, countTo, h, onSeen, paperBill, pile, rupees, show, state, swipe } from "./lib.js";

const BILL = [
  { label: "Notebook set", amount: "₹199" }, { label: "Delivery", amount: "₹40" },
  { label: "Handling fee", amount: "₹49", marked: true },
];

// ---------- example bills to play with. Shops and amounts are made up. ----------

export const EXAMPLES = {
  grocery: { name: "Groceries", field: "pink", shop: "Example grocery app", items: [["Milk, 1 litre", 6800], ["Bread", 4500], ["Bananas", 5400]], adds: [
    ["Delivery", 3000, "The cost of bringing it to you. It often drops to zero above a minimum order."],
    ["Handling fee", 1300, "A flat charge on every order, on top of delivery. You can't remove it, but another app may charge less."],
    ["Small cart fee", 2000, "Charged because the cart is under the minimum. Adding more only helps if you need it anyway."]] },
  food: { name: "Food delivery", field: "orange", shop: "Example food app", items: [["Veg biryani", 24900], ["Raita", 4000]], adds: [
    ["Delivery", 3500, "The cost of bringing it to you. It can change with distance and weather."],
    ["Platform fee", 1800, "A flat charge for using the app. Picking up from the restaurant may avoid it."],
    ["Packing", 2000, "Set by the restaurant. Compare it with the price of eating in."]] },
  ticket: { name: "Movie tickets", field: "cyan", shop: "Example ticket site", items: [["2 seats", 50000]], adds: [
    ["Convenience fee", 5900, "A charge for booking online. The counter may not charge it."],
    ["Donation", 200, "This was ticked for you. Untick it if you didn't mean to give.", "ticked"]] },
};

export function exampleBill(key) {
  const b = EXAMPLES[key], off = new Set();
  const first = b.items.reduce((n, [, p]) => n + p, 0);
  const total = () => b.adds.reduce((n, [, p], i) => (off.has(i) ? n : n + p), first);
  const flip = (i) => (row, say) => h("button", { type: "button", class: "link", onclick: () => {
    const was = total();
    if (off.has(i)) off.delete(i); else off.add(i);
    row.classList.toggle("off", off.has(i));
    countTo(bill.sum, was, total(), rupees, 450);
    say();
    bill.tell.querySelector(".link").focus();
  } }, off.has(i) ? "Put it back" : "Take it off");
  const bill = paperBill({ note: b.shop, total: rupees(total()),
    lines: [...b.items.map(([label, p]) => ({ label, amount: rupees(p) })),
      ...b.adds.map(([label, p, what, ticked], i) => ({ label, amount: rupees(p), marked: true, tell: { title: `${label}, ${rupees(p)}`, what, act: ticked && flip(i) } }))],
    rest: [h("p", {}, h("strong", {}, `${rupees(total() - first)} was added after the first price.`)), h("p", {}, "Point at or tap a yellow line to see what it is.")] });
  return Object.assign(bill, { first, total: total(), adds: b.adds.map(([, p]) => p) });
}

// A new bill drops onto the pile, then the charges slide in one by one and the total climbs.
export function dealBill(bill) {
  if (calm()) return;
  animate(bill.paper, [{ transform: "translateY(-70px) rotate(7deg)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 520 });
  bill.rows.slice(-bill.adds.length).forEach((row, i) => animate(row, [{ transform: "translateX(110px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 420, delay: 380 + i * 140 }));
  countTo(bill.sum, bill.first, bill.total, rupees, 140 * bill.adds.length + 200, 480);
}

const FILM_MS = 6400;
let seenThisVisit = false;

function film(page, bill, hero) {
  const words = h("div", { class: "film-words", "aria-hidden": "true" });
  const saw = h("p", {}, "You saw", h("strong", {}, rupees(bill.first)));
  const amount = h("strong", { class: "film-pay" }, rupees(bill.first));
  const pay = h("p", {}, "You pay", amount);
  words.append(saw, pay);
  const washes = [h("span"), h("span")];
  const stage = h("div", { class: "film-stage", "aria-hidden": "true" }, washes);
  const items = bill.rows.slice(0, -bill.adds.length), fees = bill.rows.slice(-bill.adds.length);
  bill.sum.textContent = rupees(bill.total);
  const skip = h("button", { type: "button", class: "film-skip" }, "Skip");
  page.prepend(stage);
  page.append(words, skip);
  document.body.classList.add("filming");
  scrollTo(0, 0);

  const wide = innerWidth > 820;
  const box = bill.slot.getBoundingClientRect(), fee = fees[Math.floor(fees.length / 2)].getBoundingClientRect();
  const floor = Math.min(1, hero.getBoundingClientRect().bottom / innerHeight);
  const cx = box.left + box.width / 2, cy = box.top + box.height / 2;
  // Where the camera looks: the bill, big, on the right (or lower half of a phone).
  const at = (scale, x, y, px = cx, py = cy) => `translate(${x - px}px, ${y - py}px) scale(${scale})`;
  const X = innerWidth * (wide ? 0.7 : 0.5), Y = innerHeight * (wide ? 0.52 : 0.64);
  const big = Math.min(wide ? 1.5 : 1, (innerHeight * (wide ? 0.84 : 0.6)) / box.height);
  const near = wide ? big * 1.28 : Math.min(big * 1.25, (innerWidth * 0.95) / box.width);
  const feeY = fee.top + fee.height / 2 - cy;     // the added lines, measured from the bill's middle
  const T = (ms) => ms / FILM_MS;
  const all = [];
  const run = (el, frames, more = {}) => { const a = el.animate(frames, { duration: FILM_MS, fill: "both", easing: "linear", ...more }); all.push(a); return a; };
  const soft = "cubic-bezier(.65,0,.2,1)", snap = "cubic-bezier(.2,1.3,.4,1)";

  // Colour fills the window and changes as charges arrive, then folds up to the top of the page.
  // Everything in the film moves by transform or opacity alone: anything else is redrawn on every frame.
  const full = "scale(1, 1)", folded = `scale(1, ${floor})`;
  run(stage, [{ transform: full, offset: 0 }, { transform: full, offset: T(4900), easing: soft }, { transform: folded, offset: T(5900) }, { transform: folded, offset: 1 }]);
  const feeAt = fees.map((_, i) => 2400 + i * 480), feesIn = feeAt.at(-1) + 400;
  const wash = (el, from, side) => run(el, [{ transform: side, offset: 0 }, { transform: side, offset: T(from), easing: soft }, { transform: "none", offset: T(from + 620) }, { transform: "none", offset: 1 }]);
  wash(washes[0], feeAt[0] - 100, "translateX(101%)");
  wash(washes[1], feeAt.at(-1) + 100, "translateY(101%)");
  // The camera.
  run(bill.slot, [
    { transform: at(big * 1.06, X, Y), offset: 0 }, { transform: at(big, X, Y), offset: T(2300), easing: soft },
    { transform: at(near, X, Y - feeY * near), offset: T(3050) }, { transform: at(near * 1.03, X, Y - feeY * near), offset: T(4700), easing: soft },
    { transform: "none", offset: T(5900) }, { transform: "none", offset: 1 }]);
  // The bill prints: title, what you chose ... a pause ... then one charge after another, and the total.
  const show_ = (part) => `translateY(${100 - part * 100}%)`;
  const h0 = bill.paper.offsetHeight;
  const upTo = (el) => (el.offsetTop + el.offsetHeight) / h0;
  bill.slot.classList.add("printing");
  const prints = [{ transform: show_(0), offset: 0 }, { transform: show_(0), offset: T(250), easing: snap }, { transform: show_(items[0].offsetTop / h0), offset: T(650), easing: snap }];
  items.forEach((row, i) => prints.push({ transform: show_(upTo(row)), offset: T(650 + ((i + 1) * 950) / items.length), easing: snap }));
  fees.forEach((row, i) => prints.push({ transform: show_(upTo(i ? fees[i - 1] : items.at(-1))), offset: T(feeAt[i]), easing: snap }, { transform: show_(upTo(row)), offset: T(feeAt[i] + 300) }));
  prints.push({ transform: show_(upTo(fees.at(-1))), offset: T(feesIn), easing: snap }, { transform: show_(1), offset: T(feesIn + 350) }, { transform: show_(1), offset: 1 });
  run(bill.paper, prints);
  fees.forEach((row, i) => { const a = swipe(row, feeAt[i] + 250, 420); if (a) all.push(a); });
  // The words.
  const line = (el, from, to) => run(el, [
    { opacity: 0, transform: "translateY(40%)", offset: 0 }, { opacity: 0, transform: "translateY(40%)", offset: T(from), easing: EASE },
    { opacity: 1, transform: "none", offset: T(from + 450) }, { opacity: 1, transform: "none", offset: T(to), easing: "ease-in" },
    { opacity: 0, transform: "translateY(-30%)", offset: T(to + 300) }, { opacity: 0, transform: "translateY(-30%)", offset: 1 }]);
  line(saw, 900, 4700);
  line(pay, 2200, 4850);
  let sofar = bill.first;
  const counts = bill.adds.map((p, i) => setTimeout(() => { countTo(amount, sofar, sofar + p, rupees, 280); sofar += p; }, feeAt[i] + 150));
  run(amount, [{ transform: "scaleX(0)", offset: 0 }, { transform: "scaleX(0)", offset: T(feesIn), easing: soft }, { transform: "scaleX(1)", offset: T(feesIn + 450) }, { transform: "scaleX(1)", offset: 1 }], { pseudoElement: "::before" });
  // The page arrives, headline first.
  [document.getElementById("bar"), ...page.querySelectorAll("[data-arrive], .hero .tell")].forEach((el, i) => run(el, [
    { opacity: 0, transform: "translateY(24px)", offset: 0 }, { opacity: 0, transform: "translateY(24px)", offset: T(5100 + i * 110), easing: EASE },
    { opacity: 1, transform: "none", offset: T(5700 + i * 110) }, { opacity: 1, transform: "none", offset: 1 }]));

  let over = false;
  const end = () => {
    if (over) return;
    over = true;
    counts.forEach(clearTimeout);
    all.forEach((a) => a.cancel());
    bill.slot.classList.remove("printing");
    document.body.classList.remove("filming");
    removeEventListener("keydown", onKey);
    removeEventListener("resize", end);
    [stage, words, skip].forEach((el) => el.remove());
    page.querySelectorAll(".under").forEach((u) => animate(u, [{ opacity: 0, transform: "none" }, {}], { duration: 500 }));
  };
  const onKey = (e) => { if (e.key === "Escape") end(); };
  skip.addEventListener("click", end);
  addEventListener("keydown", onKey);
  addEventListener("resize", end);
  all[0].finished.then(end).catch(() => {});
  beforeLeaving(end);
}

// ---------- how it works: one sheet that changes as you go through the steps ----------

const RAW = ["Home / Cart (1)", "Notebook set (pack of 3)", "In stock", "₹199.00", "Qty 1  Delete  Save for later",
             "Delivery ₹40.00", "Handling fee ₹49.00", "Order total ₹288.00", "People also bought"];
const STEPS = [
  ["Copy the page", "Open your cart or the final bill in the shop. Select everything and copy it, clutter and all."],
  ["Paste it here", "We pull out the prices and drop the rest. You check that we read them right."],
  ["See what was added", "Tell us the first price you saw. We mark what came later and check the sum."],
];

function howItWorks() {
  const raw = h("div", { class: "sheet-raw" }, RAW.map((t) => h("p", {}, h("span", {}, t))));
  const tidy = paperBill({ title: "What we read", lines: BILL, total: "₹288" });
  const sheet = h("div", { class: "sheet", "data-step": "0", "aria-hidden": "true" }, raw, h("div", { class: "sheet-bill" }, tidy.slot));
  let timer = null;
  const go = (n, byHand) => {
    if (byHand) clearInterval(timer);
    const before = Number(sheet.dataset.step);
    sheet.dataset.step = String(n);
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", String(i === n)));
    if (n === 0) [...raw.children].forEach((p, i) => animate(p.firstChild, [{ backgroundSize: "0% 100%" }, { backgroundSize: "100% 100%" }], { duration: 260, delay: 250 + i * 70 }));
    if (n === 1 && before === 0) tidy.rows.concat(tidy.sum.parentElement).forEach((r, i) => animate(r, [{ opacity: 0, transform: "translate(-40px, -18px) rotate(-2deg)" }, { opacity: 1, transform: "none" }], { duration: 480, delay: 160 + i * 90 }));
    if (n === 2) swipe(tidy.rows[2], 200);
  };
  const buttons = STEPS.map(([name, text], i) => h("button", { type: "button", class: "step", "aria-pressed": String(i === 0), onclick: () => go(i, true) },
    h("span", { class: "step-name" }, name), h("span", { class: "step-text" }, text)));
  onSeen(sheet, () => {
    go(0);
    if (calm()) return;
    let n = 0;
    timer = setInterval(() => { n += 1; go(n); if (n === 2) clearInterval(timer); }, 2300);
  });
  beforeLeaving(() => clearInterval(timer));
  return h("section", { class: "how", "aria-labelledby": "h-how" },
    h("div", { class: "how-steps" }, h("h2", { id: "h-how", class: "large" }, "Three steps, any shop"),
      h("ol", {}, buttons.map((b) => h("li", {}, b)))), sheet);
}

// A drawing of the button at work: a browser window with the panel open over a shop's bill.
export function chromePicture() {
  const line = (cls) => h("span", { class: `ghost ${cls}` });
  return h("div", { class: "browser", "aria-hidden": "true" },
    h("div", { class: "browser-bar" }, h("span", { class: "browser-address" }, "example-shop.in/bill"), h("span", { class: "browser-button" }, mark(22))),
    h("div", { class: "browser-page" }, line("w1"), line("w2"), line("w3"), line("w2"), line("w4"),
      h("div", { class: "browser-panel" }, h("strong", {}, "Example shop"), h("span", {}, "First page, read"), h("span", {}, "Final bill, read"), h("span", { class: "button" }, "See the result"))));
}

// ---------- the page ----------

export function squares(caught, total, delay = 9) {
  const box = h("div", { class: "squares", role: "img", "aria-label": `${total} squares, ${caught} of them yellow` },
    Array.from({ length: total }, (_, i) => h("span", { class: i < caught ? "sq sq-on" : "sq" })));
  onSeen(box, () => [...box.children].forEach((s, i) => animate(s, [{ transform: "scale(0)" }, { transform: "scale(1.25)", offset: 0.7 }, { transform: "none" }], { duration: 380, delay: i * delay })));
  // The squares swell around the pointer, like pressing on a page of stickers.
  let seen = 0;
  box.addEventListener("pointermove", (e) => {
    if (calm() || e.pointerType === "touch") return;
    cancelAnimationFrame(seen);
    seen = requestAnimationFrame(() => {
      const at = box.getBoundingClientRect();
      for (const s of box.children) {
        const far = Math.hypot(e.clientX - at.left - (s.offsetLeft - box.offsetLeft) - s.offsetWidth / 2, e.clientY - at.top - (s.offsetTop - box.offsetTop) - s.offsetHeight / 2);
        s.style.transform = far < 90 ? `scale(${1 + 0.55 * (1 - far / 90)})` : "";
      }
    });
  });
  box.addEventListener("pointerleave", () => { cancelAnimationFrame(seen); for (const s of box.children) s.style.transform = ""; });
  return box;
}

// Two sliders and what small charges come to in a year. The person sets both numbers.
function yearly() {
  const slider = (id, label, more) => {
    const out = h("output", { for: id }), input = h("input", { id, type: "range", ...more, oninput: () => work() });
    return { input, out, box: h("div", {}, h("label", { for: id }, h("span", {}, label), out), input) };
  };
  const orders = slider("orders", "Orders a week", { min: 1, max: 14, value: 4 }), fee = slider("fee", "Extra charges on each", { min: 5, max: 100, value: 30 });
  const month = h("p", {}), year = h("output", { class: "year", for: "orders fee" });
  const stack = h("div", { class: "stack", "aria-hidden": "true" }, Array.from({ length: 12 }, () => h("span")));
  const work = () => {
    const n = Number(orders.input.value), f = Number(fee.input.value), all = n * f * 52;
    orders.out.textContent = String(n);
    fee.out.textContent = rupees(f * 100);
    for (const { input } of [orders, fee]) input.style.setProperty("--at", `${((input.value - input.min) / (input.max - input.min)) * 100}%`);
    month.textContent = `About ${rupees(Math.round(all / 12) * 100)} a month. In a year, that's`;
    year.textContent = rupees(all * 100);
    [...stack.children].forEach((s, i) => { s.style.transform = `scaleY(${((i + 1) / 12) * Math.min(1, 0.12 + all / 30000)})`; });
  };
  work();
  onSeen(stack, () => [...stack.children].forEach((s, i) => animate(s, [{ transform: "scaleY(0)" }, {}], { duration: 600, delay: i * 45 })));
  return h("section", { class: "calc", "aria-labelledby": "h-calc" }, h("div", { class: "calc-in" },
    h("div", {}, h("h2", { id: "h-calc", class: "large" }, "Small fees, every order"), orders.box, fee.box), h("div", {}, month, year, stack)));
}

export function renderLanding() {
  const start = state.me ? "#/check" : "#/sign-in";
  let key = "grocery", bill = exampleBill(key);
  const panel = h("div", { class: "hero-panel" }, pile(bill), bill.tell);
  const fields = h("div", { class: "washes", "aria-hidden": "true" });
  const bar = document.getElementById("bar");
  // Picking another bill wipes its colour across the top of the page, header included.
  const pick = (next) => {
    if (next === key) return;
    key = next;
    picks.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.key === key)));
    bill = exampleBill(key);
    panel.replaceChildren(pile(bill), bill.tell);
    dealBill(bill);
    const field = EXAMPLES[key].field;
    const settle = () => { if (key !== next || !page.isConnected) return; hero.dataset.field = field; document.body.dataset.field = field; clear(); };
    if (calm()) { settle(); return; }
    const spans = [h("span", { "data-field": field }), h("span", { "data-field": field, class: "bar-field" })];
    fields.append(spans[0]);
    bar.append(spans[1]);
    const wipes = spans.map((el) => animate(el, [{ transform: "translateX(100%)" }, { transform: "none" }], { duration: 520 }));
    wipes[0].finished.then(settle).catch(() => {});
  };
  const clear = () => { fields.replaceChildren(); bar.querySelectorAll(".bar-field").forEach((el) => el.remove()); };
  beforeLeaving(clear);
  const picks = Object.entries(EXAMPLES).map(([k, b]) => h("button", { type: "button", "data-key": k, "aria-pressed": String(k === key), onclick: () => pick(k) }, b.name));
  const again = h("button", { type: "button", class: "link", onclick: () => { if (!calm()) film(page, bill, hero); } }, "Play the opening again");
  const score = h("strong", {}, "101");
  const hero = h("section", { class: "hero", "data-field": EXAMPLES[key].field }, fields, h("div", { class: "hero-in" },
    h("div", { class: "hero-words" },
      h("h1", { "data-arrive": "" }, "Is your cart charging you extra?"),
      h("p", { class: "lede", "data-arrive": "" }, "Bring the bill from any shop before you pay. CheckoutLens marks what was added along the way and checks the total."),
      h("div", { class: "pick", role: "group", "aria-label": "Choose an example bill", "data-arrive": "" }, picks),
      h("p", { class: "actions", "data-arrive": "" }, h("a", { class: "button big", href: start }, "Check my bill"), !calm() && again)),
    panel));
  const page = h("div", { class: "landing" },
    hero,
    yearly(),
    howItWorks(),
    h("section", { class: "proof" }, h("div", { class: "proof-words" },
      h("h2", { class: "large" }, "It caught ", score, " of 137 real shop tricks"),
      h("p", {}, "University researchers collected these messages from shopping sites. Each square is one of them, and yellow means we caught it. It raised no false alarms on 562 ordinary sentences."),
      h("p", {}, h("a", { href: "#/accuracy" }, "How accurate is it?"))), squares(101, 137)),
    h("section", { class: "chrome" }, h("div", { class: "chrome-words" }, h("h2", { class: "large" }, "Rather not copy and paste?"),
      h("p", { class: "lede" }, "Our Chrome button reads the shop page you're on, only when you press it, and only sends it to CheckoutLens on your own computer."),
      h("p", {}, h("a", { href: "#/button" }, "Get the Chrome button"))), chromePicture()),
    h("section", { class: "never" }, h("h2", { class: "large" }, "It stays out of your way"),
      h("ul", { class: "promises" }, h("li", {}, icon("nopay", 36), h("span", {}, "It never signs in to a shop, orders or pays.")),
        h("li", {}, icon("once", 36), h("span", {}, "The text you paste is read once and not kept.")),
        h("li", {}, icon("mine", 36), h("span", {}, "Your checks are yours alone, and are deleted after 30 days."))),
      h("p", {}, h("a", { class: "button big", href: start }, "Check my bill"))));
  // The number is read from the published results, so this page cannot drift from them.
  fetch("accuracy.json").then((r) => r.json()).then((a) => {
    const all = Object.values(a.wording.patterns), sum = (k) => all.reduce((n, m) => n + m[k], 0);
    score.textContent = String(sum("found"));
    page.querySelector(".proof h2").lastChild.textContent = ` of ${sum("positive")} real shop tricks`;
    page.querySelector(".proof .squares").replaceWith(squares(sum("found"), sum("positive")));
  }).catch(() => {});
  const play = !seenThisVisit && !calm();
  if (play) state.moved = false;
  show(page);
  if (play) {
    seenThisVisit = true;
    page.classList.add("before-film");
    const go = () => { page.classList.remove("before-film"); if (page.isConnected) film(page, bill, hero); };
    // Measure with the real letters, but never wait long for them.
    Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 800))]).then(() => requestAnimationFrame(go));
  }
}
