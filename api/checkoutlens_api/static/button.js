// The Chrome button's two pages: how to add it, and the hand-over of the pages it read.

import { api, errorPanel, h, here, loading, show, state } from "./lib.js";
import { chromePicture } from "./landing.js";
import { confirmBill } from "./pages.js";

// Asks the button something. Its small script on this page answers; no answer means no button.
export function askButton(ask, wait = 700) {
  return new Promise((done) => {
    const hear = (e) => { if (e.source === window && e.origin === location.origin && e.data?.button === ask) finish(e.data.answer); };
    const finish = (answer) => { clearTimeout(timer); removeEventListener("message", hear); done(answer ?? null); };
    const timer = setTimeout(finish, wait, null);
    addEventListener("message", hear);
    window.postMessage({ checkoutlens: ask }, location.origin);
  });
}

// One box per step, so a highlighted word stays inside its sentence.
const step = (...words) => h("li", {}, h("span", {}, ...words));

export async function renderButton() {
  const still = here();
  const has = await askButton("hello", 400);
  if (!still()) return;
  show(h("section", { class: "band", "data-field": "cyan" }, h("div", { class: "page two button-top" },
      h("div", {}, h("h1", {}, "Check a bill without copying it"),
        h("p", { class: "lede" }, "Our Chrome button reads the shop page you're on when you press it, and brings the bill here."),
        has && h("p", { class: "ready", role: "status" }, "The button is in this Chrome. You're ready.")),
      chromePicture())),
    h("div", { class: "page" }, h("div", { class: "two" },
      h("section", { "aria-labelledby": "h-add" }, h("h2", { id: "h-add" }, has ? "How it was added" : "Add it to Chrome"),
        h("ol", { class: "plain-steps" },
          step("In Chrome, open ", h("code", {}, "chrome://extensions")),
          step("Turn on Developer mode, at the top right."),
          step("Choose Load unpacked, then the ", h("code", {}, "extension"), " folder inside the CheckoutLens project."),
          step("Press the puzzle piece beside the address bar and pin CheckoutLens."),
          step("Reload this page. It will say the button is ready."))),
      h("section", { "aria-labelledby": "h-use" }, h("h2", { id: "h-use" }, "Use it while you shop"),
        h("ol", { class: "plain-steps" },
          h("li", {}, "On the product page, press the button, then Check this page."),
          h("li", {}, "Do the same in the cart and on the final bill."),
          h("li", {}, "Press See the result before you pay."))),
      h("section", { "aria-labelledby": "h-reads" }, h("h2", { id: "h-reads" }, "What it reads"),
        h("p", {}, "The prices, fee and item names, tick boxes, button wording and countdowns you can see on that one page."),
        h("p", {}, "It keeps them in Chrome's memory until you save the check or close Chrome, and gives them only to CheckoutLens on this computer.")),
      h("section", { "aria-labelledby": "h-wont" }, h("h2", { id: "h-wont" }, "What it won't do"),
        h("p", {}, "It never clicks, types, orders or pays. It doesn't read anything you type."),
        h("p", {}, "It won't read a page that asks for a card, UPI, a one-time code or a password."),
        h("p", {}, "Read a shop's terms before you use the button there. If they don't allow it, paste the bill instead.")))));
}

export async function renderFromButton() {
  const still = here();
  loading();
  const got = await askButton("pages");
  if (!still()) return;
  if (!got || !got.pages.length) {
    show(h("div", { class: "page" }, h("h1", {}, got ? "No pages have been read yet" : "We can't find the Chrome button"),
      h("p", { class: "lede" }, got ? "Open a shop's page, press the button, then Check this page. Your last check may already be saved." : "It isn't in this Chrome, or this page was open before you added it. Reload the page to try again."),
      h("div", { class: "button-row" }, got ? h("a", { class: "button", href: "#/past" }, "See past checks") : h("a", { class: "button", href: "#/button" }, "Get the Chrome button"),
        h("a", { class: "button secondary", href: "#/check" }, "Paste a bill instead"))));
    return;
  }
  let read;
  try { read = await api("/v1/pages/read", { method: "POST", body: { pages: got.pages } }); } catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  const first = got.pages.length === 1 ? "the page" : `the ${got.pages.length} pages`;
  show(h("section", { class: "band", "data-field": "pink" }, h("div", { class: "page two" },
    h("div", { class: "band-words" }, h("h1", {}, "Here's the bill from your shop"),
      h("p", { class: "lede" }, `This comes from ${first} you read on ${got.host}. Check it against the shop before you go on.`),
      read.notes.map((n) => h("p", {}, n))),
    h("div", { class: "card" }, confirmBill(read, { first: read.first_paise, shop: got.host, pages: got.pages, saved: () => askButton("saved") })))));
}
