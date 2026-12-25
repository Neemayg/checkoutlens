// The panel. One press reads the page in front, once. Nothing here can reach the network: the
// extension's security policy allows no connections at all.
import { describe, shape } from "./shape.js";

const HOME = "http://127.0.0.1:8080";
const KEEP_MS = 3 * 60 * 60 * 1000, MOST = 8;
const $ = (id) => document.getElementById(id);
const REFUSALS = {
  payment: "This is a payment page, so we didn't read it. Check your bill on the page before this one.",
  code: "This page asks for a one-time code, so we didn't read it.",
  password: "This page asks for a password, so we didn't read it.",
  robot: "The shop is checking that you're not a robot. We leave that to you, and didn't read the page.",
  typed: "Something is typed on this page, and we don't read what people type. So we didn't read it.",
};

const empty = () => ({ host: "", pages: [], at: 0 });
async function load() {
  const { trail } = await chrome.storage.session.get("trail");
  return trail && Date.now() - trail.at < KEEP_MS ? trail : empty();
}

async function front() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  let url = null;
  try { url = new URL(tab.url); } catch { /* Chrome keeps the address of its own pages to itself */ }
  const web = url && ["http:", "https:"].includes(url.protocol);
  return { id: tab && tab.id, host: web ? url.hostname.replace(/^www\./, "") : "", home: Boolean(url && url.origin === HOME) };
}

function draw(trail, tab, fresh) {
  const about = trail.pages.map(describe), hasBill = about.some((a) => a.bill);
  $("slip").hidden = !about.length;
  $("where").textContent = trail.host;
  $("trail").replaceChildren(...about.map((a, i) => {
    const li = document.createElement("li"), name = document.createElement("span"), amount = document.createElement("span");
    name.textContent = a.name;
    amount.textContent = a.amount;
    if (fresh && i === about.length - 1) li.className = "new";
    li.append(name, amount);
    return li;
  }));
  $("read").disabled = !tab.host || tab.home;
  $("read").classList.toggle("quiet", hasBill);
  $("result").hidden = !about.length;
  $("result").disabled = !hasBill;
  $("again").hidden = !about.length;
  return hasBill;
}

function hint(trail, tab, hasBill) {
  if (tab.home) return "This is CheckoutLens. Go to a shop's page and press the button there.";
  if (!tab.host) return "Open a shop's page first. This one can't be read.";
  if (!trail.pages.length) return "Start on the product page, then do the same in the cart and on the final bill.";
  if (trail.host !== tab.host) return `Checking this page starts a new check, for ${tab.host}.`;
  return hasBill ? "" : "Next, open the cart or the final bill and press again.";
}

async function read(tab) {
  const run = async (file) => (await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: [file] }))[0].result;
  const why = await run("guard.js");
  if (why === null || why === undefined) return { said: "Chrome didn't let us read this page." };
  if (why) return { said: REFUSALS[why] };
  const page = shape(await run("extract.js"));
  if (!page.amounts.length) {
    return { said: page.unread || page.pictures.length ? "The prices on this page are drawn in a way we can't read. You can still type the bill in yourself." : "We can't find any prices on this page." };
  }
  let trail = await load();
  if (trail.host !== tab.host) trail = { ...empty(), host: tab.host };
  // Pressing twice on one page keeps one copy. (Chrome's storage reorders an object's keys, so the
  // rows are compared, not the objects.)
  const looks = (p) => JSON.stringify([p.heading, p.amounts.map((a) => a.row_text)]);
  const same = trail.pages.findIndex((p) => looks(p) === looks(page));
  if (same >= 0) trail.pages.splice(same, 1);
  if (trail.pages.length >= MOST) return { said: `${MOST} pages is the most for one check. See the result, or start again.` };
  trail.pages.push(page);
  trail.at = Date.now();
  await chrome.storage.session.set({ trail });
  const { bill, name } = describe(page);
  return { trail, said: bill ? `Read the ${name.toLowerCase()}.${name === "Cart" ? " Check the final bill too, if you get there." : ""}` : "Read this page. Next, open the cart or the final bill and press again." };
}

const tab = await front();
const start = await load();
$("said").textContent = hint(start, tab, draw(start, tab));
$("read").addEventListener("click", async () => {
  delete document.body.dataset.done;
  $("read").disabled = true;
  $("said").textContent = "Reading…";
  let got;
  try { got = await read(tab); } catch { got = { said: "Chrome didn't let us read this page. Reload it, then press the button again." }; }
  draw(got.trail || await load(), tab, Boolean(got.trail));
  $("said").textContent = got.said;
  document.body.dataset.done = "1";
});
$("result").addEventListener("click", () => chrome.tabs.create({ url: `${HOME}/ui/#/from-button` }));
$("again").addEventListener("click", async () => {
  await chrome.storage.session.remove("trail");
  $("said").textContent = hint(empty(), tab, draw(empty(), tab));
});
document.body.dataset.ready = "1";
