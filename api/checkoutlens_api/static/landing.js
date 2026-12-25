// The front page: a six-second opening film that settles into the page itself, then how it works.
// The film is played on the page's real bill and headline, so skipping it just means arriving.

import { icon, mark } from "./icons.js";
import { EASE, animate, beforeLeaving, calm, countTo, h, onSeen, paperBill, rupees, show, state, swipe } from "./lib.js";

const BILL = [
  { label: "Notebook set", amount: "₹199" }, { label: "Delivery", amount: "₹40" },
  { label: "Handling fee", amount: "₹49", marked: true },
];
const FILM_MS = 6400;
let seenThisVisit = false;

function film(page, bill, panel) {
  const words = h("div", { class: "film-words", "aria-hidden": "true" });
  const saw = h("p", {}, "You saw", h("strong", {}, "₹239"));
  const amount = h("strong", { class: "film-pay" }, "₹239");
  const pay = h("p", {}, "You pay", amount);
  words.append(saw, pay);
  const stage = h("div", { class: "film-stage", "aria-hidden": "true" });
  const skip = h("button", { type: "button", class: "film-skip" }, "Skip");
  page.prepend(stage);
  page.append(words, skip);
  document.body.classList.add("filming");
  scrollTo(0, 0);

  const wide = innerWidth > 820;
  const box = bill.slot.getBoundingClientRect(), fee = bill.rows[2].getBoundingClientRect();
  const hole = panel.getBoundingClientRect();
  const cx = box.left + box.width / 2, cy = box.top + box.height / 2;
  // Where the camera looks: the bill, big, on the right (or lower half of a phone).
  const at = (scale, x, y, px = cx, py = cy) => `translate(${x - px}px, ${y - py}px) scale(${scale})`;
  const X = innerWidth * (wide ? 0.7 : 0.5), Y = innerHeight * (wide ? 0.52 : 0.64);
  const big = Math.min(wide ? 1.55 : 1.05, (innerHeight * (wide ? 0.86 : 0.6)) / box.height);
  const near = wide ? big * 1.5 : Math.min(big * 1.25, (innerWidth * 0.95) / box.width);
  const feeY = fee.top + fee.height / 2 - cy;     // the fee line, measured from the bill's middle
  const T = (ms) => ms / FILM_MS;
  const all = [];
  const run = (el, frames, more = {}) => { const a = el.animate(frames, { duration: FILM_MS, fill: "both", easing: "linear", ...more }); all.push(a); return a; };
  const soft = "cubic-bezier(.65,0,.2,1)", snap = "cubic-bezier(.2,1.3,.4,1)";

  // The pink room fills the window, then folds down to the panel behind the bill. Everything in the
  // film moves by transform or opacity alone: anything else is redrawn on every frame.
  const full = "translate(0px, 0px) scale(1, 1)";
  const folded = `translate(${hole.left}px, ${hole.top}px) scale(${hole.width / stage.offsetWidth}, ${hole.height / stage.offsetHeight})`;
  run(stage, [{ transform: full, offset: 0 }, { transform: full, offset: T(4900), easing: soft }, { transform: folded, offset: T(5900) }, { transform: folded, offset: 1 }]);
  // The camera.
  run(bill.slot, [
    { transform: at(big * 1.06, X, Y), offset: 0 }, { transform: at(big, X, Y), offset: T(2500), easing: soft },
    { transform: at(near, X, Y - feeY * near), offset: T(3250) }, { transform: at(near * 1.03, X, Y - feeY * near), offset: T(4700), easing: soft },
    { transform: "none", offset: T(5900) }, { transform: "none", offset: 1 }]);
  // The bill prints: title, notebook, delivery ... a pause ... then the fee and the new total.
  const show_ = (part) => `translateY(${100 - part * 100}%)`;
  const h0 = bill.paper.offsetHeight;
  const upTo = (el) => (el.offsetTop + el.offsetHeight) / h0;
  bill.slot.classList.add("printing");
  run(bill.paper, [
    { transform: show_(0), offset: 0 }, { transform: show_(0), offset: T(250), easing: snap },
    { transform: show_(bill.rows[0].offsetTop / h0), offset: T(700), easing: snap },
    { transform: show_(upTo(bill.rows[0])), offset: T(1150), easing: snap },
    { transform: show_(upTo(bill.rows[1])), offset: T(1600) }, { transform: show_(upTo(bill.rows[1])), offset: T(2350), easing: snap },
    { transform: show_(upTo(bill.rows[2])), offset: T(2750), easing: snap }, { transform: show_(1), offset: T(3200) }, { transform: show_(1), offset: 1 }]);
  const feeSwipe = swipe(bill.rows[2], 3350, 600);
  if (feeSwipe) all.push(feeSwipe);
  // The words.
  const line = (el, from, to) => run(el, [
    { opacity: 0, transform: "translateY(40%)", offset: 0 }, { opacity: 0, transform: "translateY(40%)", offset: T(from), easing: EASE },
    { opacity: 1, transform: "none", offset: T(from + 450) }, { opacity: 1, transform: "none", offset: T(to), easing: "ease-in" },
    { opacity: 0, transform: "translateY(-30%)", offset: T(to + 300) }, { opacity: 0, transform: "translateY(-30%)", offset: 1 }]);
  line(saw, 1000, 4700);
  line(pay, 2350, 4850);
  const count = setTimeout(() => countTo(amount, 23900, 28800, rupees, 700), 2700);
  run(amount, [{ transform: "scaleX(0)", offset: 0 }, { transform: "scaleX(0)", offset: T(3500), easing: soft }, { transform: "scaleX(1)", offset: T(4000) }, { transform: "scaleX(1)", offset: 1 }], { pseudoElement: "::before" });
  // The page arrives, headline first.
  [document.getElementById("bar"), ...page.querySelectorAll("[data-arrive]")].forEach((el, i) => run(el, [
    { opacity: 0, transform: "translateY(24px)", offset: 0 }, { opacity: 0, transform: "translateY(24px)", offset: T(5100 + i * 110), easing: EASE },
    { opacity: 1, transform: "none", offset: T(5700 + i * 110) }, { opacity: 1, transform: "none", offset: 1 }]));

  let over = false;
  const end = () => {
    if (over) return;
    over = true;
    clearTimeout(count);
    all.forEach((a) => a.cancel());
    bill.slot.classList.remove("printing");
    document.body.classList.remove("filming");
    removeEventListener("keydown", onKey);
    removeEventListener("resize", end);
    [stage, words, skip].forEach((el) => el.remove());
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
    h("div", { class: "how-steps" }, h("h2", { id: "h-how" }, "Three steps, any shop"),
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
  return box;
}

export function renderLanding() {
  const start = state.me ? "#/check" : "#/sign-in";
  const bill = paperBill({ title: "Your bill", note: "Example shop", lines: BILL, total: "₹288" });
  const panel = h("div", { class: "hero-panel" }, bill.slot);
  const again = h("button", { type: "button", class: "link", onclick: () => { if (!calm()) film(page, bill, panel); } }, "Play the opening again");
  const score = h("strong", {}, "101");
  const page = h("div", { class: "landing" },
    h("section", { class: "hero" },
      h("div", { class: "hero-words" },
        h("h1", { "data-arrive": "" }, "Is your cart charging you extra?"),
        h("p", { class: "lede", "data-arrive": "" }, "Bring the bill from any shop before you pay. CheckoutLens marks what was added along the way and checks the total."),
        h("p", { class: "actions", "data-arrive": "" }, h("a", { class: "button big", href: start }, "Check my bill"), !calm() && again)),
      panel),
    howItWorks(),
    h("section", { class: "proof" }, h("div", { class: "proof-words" },
      h("h2", {}, "It caught ", score, " of 137 real shop tricks"),
      h("p", {}, "University researchers collected these messages from shopping sites. Each square is one of them, and yellow means we caught it. It raised no false alarms on 562 ordinary sentences."),
      h("p", {}, h("a", { href: "#/accuracy" }, "How accurate is it?"))), squares(101, 137)),
    h("section", { class: "chrome" }, h("div", { class: "chrome-words" }, h("h2", {}, "Rather not copy and paste?"),
      h("p", { class: "lede" }, "Our Chrome button reads the shop page you're on, only when you press it, and only sends it to CheckoutLens on your own computer."),
      h("p", {}, h("a", { href: "#/button" }, "Get the Chrome button"))), chromePicture()),
    h("section", { class: "never" }, h("h2", {}, "It stays out of your way"),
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
    const go = () => { page.classList.remove("before-film"); if (page.isConnected) film(page, bill, panel); };
    // Measure with the real letters, but never wait long for them.
    Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 800))]).then(() => requestAnimationFrame(go));
  }
}
