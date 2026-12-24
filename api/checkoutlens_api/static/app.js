// CheckoutLens. No dependencies, no build step.
// Screens: check a shop, a check's result, past checks, accuracy, and the technical record.
// Security rules kept here:
// - every value from the API is put on the page as text (textContent), never as HTML;
// - the admin token lives in this tab's sessionStorage only and is sent as a Bearer header;
// - evidence images are fetched with the token and shown from blob: URLs.

const TOKEN_KEY = "cl.token";
const STAGE_NAMES = {
  pdp: "Product page", cart: "Cart", checkout_address: "Address",
  checkout_summary: "Order summary",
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
const POLL_MS = 1500;

const main = document.getElementById("main");
const drawer = document.getElementById("drawer");
let pollTimer = null;
let blobUrls = [];

// ---------- small helpers ----------

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    // Conditional children use `cond && node`, so skip null, false and a 0 from an empty
    // length check. Real numbers are always passed as String(n).
    if (c === null || c === undefined || c === false || c === 0) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

// Conditional parts are written `cond && node`; drop the false/0/null ones.
const present = (nodes) => nodes.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false && n !== 0);

function show(...nodes) {
  releasePictures();
  main.replaceChildren(...present(nodes));
  main.focus({ preventScroll: true });
}

function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 2600);
}

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString();
}

const day = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });

const rupees = (paise) => `₹${(paise / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const patternName = (p) => PATTERN_NAMES[p] || p;

// Plain-language note for a run that did not finish. Reasons come from the worker.
const GUARD_NOTES = {
  blocked_request: "it tried to reach an order or payment address, which is always blocked",
  denied_method: "it tried a kind of request that is not allowed",
  unexpected_nav: "the page sent it somewhere the audit did not expect",
  popup: "the page opened a pop-up window",
  submit_outside_allowlist: "the page tried to submit a form the audit does not allow",
};
function failureNote(r) {
  if (r.status !== "failed" && r.status !== "partial") return null;
  const why = String(r.failure_reason || "");
  let reason = "of something that was not recorded";
  const g = why.match(/guard: (\w+)/);
  if (g) reason = `the safety guard stopped it: ${GUARD_NOTES[g[1]] || g[1]}`;
  else if (why.includes("captcha")) reason = "the page showed a CAPTCHA, which automated audits never attempt";
  else if (why.includes("auth_wall")) reason = "the page asked for a sign-in, and automated audits never sign in";
  else if (why.includes("timeout") || why.includes("Timeout")) reason = "it took longer than the time allowed";
  else if (why.includes("access_denied")) reason = "this target is not enabled for automated audits";
  else if (why.includes("scenario not available")) reason = "that scenario is not available";
  else if (why) reason = "of an error on our side";
  return h("section", { class: "part", role: "status", "aria-labelledby": "h-fail" },
    h("h2", { id: "h-fail" }, r.status === "partial" ? "One screen size did not finish" : "Why it stopped"),
    h("p", {}, `It stopped early because ${reason}.`),
    h("p", { class: "small" }, "Nothing was ordered or submitted. You can safely check the shop again."));
}
const stageName = (s) => STAGE_NAMES[s] || s || "—";
const deviceName = (d) => DEVICE_NAMES[d] || d;

class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

async function api(path, { method = "GET", body, headers = {}, raw = false, signingIn = false } = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const res = await fetch(path, {
    method, credentials: "omit", cache: "no-store",
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}),
               ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) {
    sessionStorage.removeItem(TOKEN_KEY);
    if (!signingIn) renderSignIn("You were signed out. Paste your token again.");
    throw new ApiError(401, "not signed in");
  }
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : "The request was not accepted.";
    } catch { /* not JSON */ }
    throw new ApiError(res.status, detail);
  }
  return raw ? res : res.json();
}

function errorPanel(err) {
  return h("p", { class: "error", role: "alert" }, explainError(err));
}

function explainError(err) {
  if (!(err instanceof ApiError)) return "Couldn't reach the CheckoutLens API. Check that it is running.";
  switch (err.status) {
    case 404: return "Not found. It may have been deleted.";
    case 409: return "This evidence image no longer matches its recorded hash, so it isn't shown.";
    case 410: return "This evidence image has expired and was deleted.";
    case 500: return "This report didn't pass its wording and evidence checks, so it isn't shown.";
    case 503: return "The database is unavailable. Start it and reload.";
    default: return err.message || "The request was not accepted.";
  }
}

// ---------- sign in ----------

function renderSignIn(message) {
  stopPolling();
  closeDrawer();
  document.getElementById("nav").hidden = true;
  const input = h("input", { id: "token", type: "password", autocomplete: "off", required: true,
                             minlength: 32, spellcheck: "false" });
  const err = h("p", { class: "error", role: "alert" }, message || "");
  const form = h("form", {
    class: "sign-in",
    onsubmit: async (e) => {
      e.preventDefault();
      sessionStorage.setItem(TOKEN_KEY, input.value.trim());
      try {
        await api("/v1/audits?limit=1", { signingIn: true });
        route();
      } catch (ex) {
        if (!(ex instanceof ApiError && ex.status === 401)) err.textContent = explainError(ex);
        else err.textContent = "That token wasn't accepted.";
      }
    },
  },
    h("h1", {}, "Sign in"),
    h("p", { class: "lede" }, "Paste your sign-in token. To see it, run this in the project folder: bash scripts/demo.sh token"),
    h("label", { for: "token" }, "Sign-in token"), input,
    h("p", { class: "small" }, "It stays in this browser tab and is forgotten when you close it."),
    h("div", {}, h("button", { type: "submit" }, "Sign in")), err);
  show(form);
  input.focus();
}

// ---------- pictures ----------

let pictureUrls = [];

function releasePictures() {
  for (const u of pictureUrls) URL.revokeObjectURL(u);
  pictureUrls = [];
}

// A page picture with the places a finding points at marked, like a highlighter on a bill.
async function picture(page, alt) {
  const res = await api(page.image, { raw: true });
  const url = URL.createObjectURL(await res.blob());
  pictureUrls.push(url);
  const img = h("img", { src: url, alt });
  await img.decode();
  const w = img.naturalWidth / page.dpr, ht = img.naturalHeight / page.dpr;
  const marks = page.marks.map(([x, y, bw, bh]) => {
    const m = h("span", { class: "mark" });
    m.style.left = `${(x / w) * 100}%`;
    m.style.top = `${(y / ht) * 100}%`;
    m.style.width = `${(bw / w) * 100}%`;
    m.style.height = `${(bh / ht) * 100}%`;
    return m;
  });
  const box = h("span", { class: `shot${w > 700 ? " shot-wide" : ""}` }, img, marks);
  // Start at the first mark, so what matters is in view without scrolling.
  box.dataset.focus = page.marks.length ? String(Math.min(...page.marks.map((m) => m[1])) / ht) : "0";
  return box;
}

async function openViewer(pages, index, opener) {
  const viewer = document.getElementById("viewer");
  const page = pages[index];
  const step = (d) => h("button", {
    type: "button", class: "secondary", "aria-disabled": pages[index + d] ? null : "true",
    onclick: () => { if (pages[index + d]) openViewer(pages, index + d, opener); },
  }, d < 0 ? "Previous page" : "Next page");
  const body = h("div", { class: "viewer-body", tabindex: "0", role: "region", "aria-label": "Page picture" });
  viewer.replaceChildren(
    h("div", { class: "viewer-head" },
      h("h2", { id: "viewer-title" }, page.name, page.price && h("span", { class: "muted" }, ` ${page.price}`)),
      h("div", { class: "viewer-actions" }, step(-1), step(1),
        h("button", { type: "button", onclick: () => viewer.close() }, "Close"))),
    body);
  if (!viewer.open) {
    viewer.showModal();
    viewer.onclose = () => { viewer.replaceChildren(); if (opener.isConnected) opener.focus(); };
  }
  try {
    const box = await picture(page, `${page.name} as the shopper saw it`);
    body.replaceChildren(box);
    body.scrollTop = Math.max(0, Number(box.dataset.focus) * box.clientHeight - 120);
  } catch (e) { body.replaceChildren(errorPanel(e)); }
}

// ---------- check a shop (home) ----------

function outcome(a) {
  if (a.status === "queued") return "Waiting to start";
  if (a.status === "running") return "Checking now";
  if (a.status === "failed") return "Couldn't finish";
  const n = a.concerns ?? a.observed;
  const text = n ? `${n} ${n === 1 ? "thing" : "things"} to look at` : a.unsure ? "Couldn't check everything" : "Nothing unexpected";
  return a.status === "partial" ? `${text}, not every screen finished` : text;
}

function checkList(audits) {
  return h("ul", { class: "checks" }, audits.map((a) => h("li", {},
    h("a", { href: `#/audit/${a.audit_id}` }, a.title || a.scenario_id || a.journey_id),
    h("span", { class: a.status === "succeeded" && (a.concerns ?? a.observed) ? "found" : "muted" }, outcome(a)),
    h("span", { class: "muted when" }, when(a.created_at)))));
}

async function renderHome() {
  show(h("p", { class: "muted" }, "Loading…"));
  let targets, scenarios, past;
  try {
    [targets, scenarios, past] = await Promise.all(
      [api("/v1/targets"), api("/v1/patternlab/scenarios"), api("/v1/audits?limit=5")]);
  } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  setDisclaimer(past.disclaimer);
  const target = targets.targets.find((t) => t.can_audit);
  const all = scenarios.scenarios;
  const featured = all.filter((s) => s.featured !== null && s.featured !== undefined)
    .sort((a, b) => a.featured - b.featured);
  const rest = all.filter((s) => !featured.includes(s));
  const err = h("p", { class: "error", role: "alert" });
  const more = h("select", { id: "more" },
    h("option", { value: "" }, "None, use the choice above"),
    rest.map((s) => h("option", { value: s.id }, `${s.title} (${s.name})`)));
  const submit = h("button", { type: "submit", class: "big" }, "Check this shop");
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      const scenario = more.value || new FormData(form).get("shop");
      if (!scenario) { err.textContent = "Choose a shop first."; return; }
      const devices = [...form.querySelectorAll("input[name=device]:checked")].map((i) => i.value);
      if (!devices.length) { err.textContent = "Choose at least one screen size."; return; }
      submit.disabled = true;
      err.textContent = "";
      try {
        const r = await api("/v1/audits", {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID().replaceAll("-", "") },
          body: { target_id: target.id, scenario_id: scenario, devices },
        });
        location.hash = `#/audit/${r.audit_id}`;
      } catch (ex) {
        if (ex.status !== 401) err.textContent = explainError(ex);
        submit.disabled = false;
      }
    },
  },
    h("fieldset", { class: "shops" }, h("legend", {}, "Pick a demo shop"),
      featured.map((s, i) => h("label", {},
        h("input", { type: "radio", name: "shop", value: s.id, checked: i === 0 }), h("span", {}, s.title)))),
    h("details", { class: "more" }, h("summary", {}, "More choices"),
      rest.length && [h("label", { for: "more" }, `Another demo shop (${rest.length})`), more],
      h("fieldset", {}, h("legend", {}, "Screen sizes"),
        Object.keys(DEVICE_NAMES).map((d) => h("label", { class: "check" },
          h("input", { type: "checkbox", name: "device", value: d, checked: true }), deviceName(d))))),
    submit, err);
  show(
    h("h1", {}, "See what a checkout adds to your bill"),
    h("p", { class: "lede" }, "CheckoutLens shops the way you would and stops before paying. Then it marks every charge that wasn't there when you started."),
    h("div", { class: "home" },
      h("section", { "aria-label": "Start a check" },
        target ? form : h("p", {}, "The demo shop isn't switched on. Run bash scripts/demo.sh in the project folder, then reload.")),
      h("section", { "aria-labelledby": "h-recent" },
        h("h2", { id: "h-recent" }, "Recent checks"),
        past.audits.length
          ? [checkList(past.audits), h("p", {}, h("a", { href: "#/checks" }, "See all past checks"))]
          : h("p", { class: "muted" }, "Your checks will be listed here."),
        h("h2", {}, "What about real shops?"),
        h("p", {}, "Not yet. For now it only checks demo shops we built, where we know exactly what was planted. Checking your own order on a real shop is the next step."))));
}

async function renderChecks() {
  show(h("p", { class: "muted" }, "Loading…"));
  let data;
  try { data = await api("/v1/audits?limit=100"); } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  setDisclaimer(data.disclaimer);
  show(h("h1", {}, "Past checks"),
       data.audits.length ? checkList(data.audits)
         : h("p", {}, "No checks yet. ", h("a", { href: "#/" }, "Check a shop"), " to see one here."));
  if (data.audits.some((a) => a.status === "queued" || a.status === "running")) pollTimer = setTimeout(route, 5000);
}

// ---------- a check's result ----------

const RUN_STAGES = [["pdp", "Product page"], ["cart", "Cart"], ["checkout_address", "Address page"],
                    ["checkout_summary", "Final bill"], ["checking", "Looking for surprises"]];
let shownProgress = "";

// What the worker is doing now. Stages come from the run itself, not from a timer.
function runningView(s) {
  const at = s.progress;
  const devices = s.devices || Object.keys(DEVICE_NAMES);
  const nowDevice = at ? devices.indexOf(at.device) : -1;
  const nowStage = at ? (at.stage === "account" ? 3.5 : RUN_STAGES.findIndex(([k]) => k === at.stage)) : -1;
  return [
    h("h1", {}, s.headline),
    h("p", { class: "lede" }, s.title ? `Demo shop: ${s.title}. ` : "", "This usually takes under a minute. Nothing is ordered or paid."),
    h("p", { role: "status" }, !at ? (s.status === "queued" ? "Waiting for its turn." : "Opening the shop.")
      : `On the ${deviceName(at.device).toLowerCase()} screen: ${at.stage === "account" ? "trying to cancel a plan" : (RUN_STAGES[Math.floor(nowStage)] || ["", "working"])[1].toLowerCase()}.`),
    h("div", { class: "runs" }, devices.map((d, di) => h("section", { "aria-label": `${deviceName(d)} screen` },
      h("h2", {}, deviceName(d)),
      h("ol", { class: "steps" }, RUN_STAGES.map(([, name], i) => {
        const state = di < nowDevice || (di === nowDevice && i < nowStage) ? "done"
          : di === nowDevice && i === Math.floor(nowStage) ? "now" : "todo";
        return h("li", { class: `step-${state}` }, name,
          h("span", { class: "sr" }, state === "done" ? ", done" : state === "now" ? ", happening now" : ", still to come"));
      }))))),
  ];
}

function billTable(b) {
  const folded = b.rows.some((r) => r.folded_away);
  return [h("table", { class: "bill" },
    h("caption", { class: "sr" }, "The final bill, line by line"),
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Your bill"), h("th", { scope: "col" }, "First shown"),
      h("th", { scope: "col", class: "num" }, "Amount"))),
    h("tbody", {}, b.rows.map((r) => h("tr", {},
      h("td", {}, h("span", { class: r.note && "marked" }, r.label), r.note && h("span", { class: "why" }, r.note),
        r.included && h("span", { class: "why" }, "Already inside the price")),
      h("td", {}, r.first_shown), h("td", { class: "num" }, h("span", { class: r.note && "marked" }, r.amount))))),
    h("tfoot", {}, h("tr", {}, h("th", { scope: "row" }, "Total"),
      h("td", {}, b.adds_up ? "Adds up correctly" : `Lines and total differ by ${b.gap}`), h("td", { class: "num" }, b.total)))),
    folded && h("p", { class: "small" }, "Some lines were folded away on the page until opened.")];
}

function pageStrip(view) {
  const pages = view.pages;
  return h("ol", { class: "strip" }, pages.map((p, i) => {
    const frame = h("span", { class: "frame" }, h("span", { class: "muted" }, p.image ? "Loading picture…" : "Picture deleted after 30 days"));
    const caption = [h("span", { class: "strip-name" }, p.name), p.price && h("span", { class: "strip-price" }, p.price)];
    const el = p.image
      ? h("button", { type: "button", class: "thumb", onclick: () => openViewer(pages.filter((x) => x.image), pages.filter((x) => x.image).indexOf(p), el) }, frame, caption,
          h("span", { class: "sr" }, ", open a larger picture"))
      : h("span", { class: "thumb" }, frame, caption);
    if (p.image) {
      picture(p, "").then((box) => {
        if (!frame.isConnected) return;
        frame.replaceChildren(box);
        frame.scrollTop = Math.max(0, Number(box.dataset.focus) * box.clientHeight - 60);
      }).catch(() => frame.replaceChildren(h("span", { class: "muted" }, "Picture not available")));
    }
    return h("li", {}, el);
  }));
}

function resultBody(s, device) {
  const view = s.views[device];
  if (!view) return null;
  return [
    h("section", { "aria-labelledby": "h-pages" },
      h("h2", { id: "h-pages" }, "What it saw, page by page"), pageStrip(view)),
    h("section", { "aria-labelledby": "h-bill" }, h("h2", { id: "h-bill" }, "The bill"),
      view.bill ? billTable(view.bill)
        : h("p", {}, "The bill couldn't be read as text, so no amounts are shown here. Open the last picture to read it yourself.")),
  ];
}

function deviceSwitch(s, holder) {
  const names = Object.keys(s.views);
  if (names.length < 2) return null;
  const buttons = names.map((d, i) => h("button", {
    type: "button", class: "secondary", "aria-pressed": i === 0 ? "true" : "false",
    onclick: () => {
      for (const b of buttons) b.setAttribute("aria-pressed", String(b === buttons[i]));
      holder.replaceChildren(...present([resultBody(s, d)]));
    },
  }, deviceName(d)));
  return h("div", { class: "switch", role: "group", "aria-label": "Screen size" }, buttons);
}

async function renderAudit(id) {
  let s;
  if (!main.querySelector(".runs")) show(h("p", { class: "muted" }, "Loading…"));
  try { s = await api(`/v1/audits/${encodeURIComponent(id)}/story`); }
  catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  if (location.hash !== `#/audit/${id}`) return;
  setDisclaimer(s.disclaimer);
  if (s.status === "queued" || s.status === "running") {
    const key = `${id}|${s.status}|${JSON.stringify(s.progress)}`;
    if (key !== shownProgress || !main.querySelector(".runs")) {
      const first = !main.querySelector(".runs");
      if (first) show(runningView(s)); else main.replaceChildren(...present(runningView(s)));
      shownProgress = key;
    }
    pollTimer = setTimeout(route, POLL_MS);
    return;
  }
  const holder = h("div", {});
  const first = "desktop_1366" in s.views ? "desktop_1366" : Object.keys(s.views)[0];
  holder.replaceChildren(...present([first && resultBody(s, first)]));
  show(
    s.title && h("p", { class: "muted" }, `Demo shop: ${s.title}`),
    h("h1", {}, s.headline),
    s.subline && h("p", { class: "lede" }, s.subline),
    failureNote(s),
    s.concerns.length > 0 && h("section", { "aria-labelledby": "h-look" },
      h("h2", { id: "h-look" }, "Worth a look before you pay"),
      s.concerns.map((c) => h("article", { class: "concern" },
        h("h3", {}, c.title), h("p", {}, c.what), h("p", {}, c.advice),
        c.unsure && h("p", { class: "muted" }, "We're less sure about this one. It can also happen for ordinary reasons."),
        c.devices.length === 1 && Object.keys(s.views).length > 1 && h("p", { class: "muted" }, `Seen on the ${deviceName(c.devices[0]).toLowerCase()} screen only.`)))),
    deviceSwitch(s, holder), holder,
    h("section", { "aria-labelledby": "h-also" },
      h("h2", { id: "h-also" }, "What else was checked"),
      s.clear.length > 0 && h("p", {}, `Nothing found: ${s.clear.map((c, i) => (i ? c.charAt(0).toLowerCase() + c.slice(1) : c)).join(", ")}.`),
      s.unsure.length > 0 && [h("p", {}, "Couldn't be judged:"),
        h("ul", {}, s.unsure.map((u) => h("li", {}, `${u.check}. ${u.why}`)))]),
    h("p", { class: "after" }, h("a", { href: "#/" }, "Check another shop"), h("a", { href: `#/audit/${id}/record` }, "Technical record and review")),
  );
}

// ---------- report ----------

function track(report) {
  const rows = Object.entries(report.coverage).map(([device, c]) => {
    const stages = Object.entries(c.stages).map(([s, state]) =>
      h("span", { class: `stage${state === "captured" ? "" : " stage-missing"}`,
                  title: `${stageName(s)}: ${state}` }, stageName(s)));
    const reached = c.boundary === "reached";
    return h("div", { class: "track-row" },
      h("div", { class: "track-device" }, deviceName(device),
        h("div", { class: `small status status-${c.status}` }, c.status)),
      h("div", { class: "track-stages" },
        stages.length ? stages : h("span", { class: "small" }, "Nothing captured"),
        h("span", { class: `boundary${reached ? "" : " boundary-not"}` },
          reached ? "Stopped at order summary" : "Boundary not reached")));
  });
  return h("div", { class: "track" }, rows.length ? rows : h("p", { class: "small" }, "No device has run yet."));
}

function guardPanel(g) {
  if (!g.count) return h("p", {}, "No requests or navigations were blocked.");
  return h("div", {},
    h("p", {}, `${g.count} blocked by the safety guard. Blocking is expected when a page tries to place an order or leave the allowed site.`),
    h("ul", { class: "guard-list" }, g.events.map((e) =>
      h("li", {}, `${deviceName(e.device)}, step ${e.step_idx ?? "—"}: ${e.kind.replaceAll("_", " ")}${e.detail ? ` — ${e.detail}` : ""}`))));
}

function explanation(ex) {
  if (!ex) return null;
  const parts = [];
  if (ex.what) parts.push(h("p", {}, ex.what));
  if (ex.why) parts.push(h("p", {}, ex.why));
  if (ex.expected) parts.push(h("p", { class: "small" }, ex.expected));
  if (ex.cannot_conclude) parts.push(h("p", { class: "cannot" }, `Can't conclude: ${ex.cannot_conclude}`));
  return h("div", { class: "explain" }, parts);
}

function findingCard(f, report) {
  const observed = f.status === "observed";
  const facts = h("dl", { class: "facts" },
    h("dt", {}, "Device"), h("dd", {}, deviceName(f.device)),
    h("dt", {}, "Stage"), h("dd", {}, stageName(f.stage)),
    observed && h("dt", {}, "Confidence"), observed && h("dd", {}, f.confidence),
    f.signal_ids?.length && h("dt", {}, "Signals"), f.signal_ids?.length && h("dd", {}, f.signal_ids.join(", ")),
    f.limitations?.length && h("dt", {}, "Limitations"), f.limitations?.length && h("dd", {}, f.limitations.join(", ")),
    !observed && h("dt", {}, "Reason"), !observed && h("dd", {}, f.reason || "—"));
  const reviewTag = observed && h("span", { class: `tag ${f.review_status === "agree_observed" ? "tag-agree" : "tag-plain"}` },
    f.review_status === "not_reviewed" ? "Not reviewed" : DECISION_NAMES[f.review_status]);
  return h("article", { class: `finding${observed ? "" : " finding-ne"}`, "aria-label": f.title || patternName(f.pattern) },
    h("div", { class: "finding-head" },
      h("h3", {}, f.title || `${patternName(f.pattern)} not evaluated`),
      h("span", {}, h("span", { class: `tag ${observed ? "tag-observed" : "tag-ne"}` },
        observed ? "Observed — needs review" : "Not evaluated"), " ", reviewTag)),
    facts,
    explanation(f.explanation),
    observed && h("div", { class: "finding-actions" },
      h("button", { type: "button", class: "secondary", onclick: () => openDrawer(f, report) },
        `Open evidence and review (${f.evidence.length})`)));
}

async function renderRecord(id) {
  show(h("p", { class: "small" }, "Loading report…"));
  let r;
  try { r = await api(`/v1/audits/${encodeURIComponent(id)}/report`); }
  catch (e) { if (e.status !== 401) show(h("p", {}, h("a", { href: "#/checks" }, "Past checks")), errorPanel(e)); return; }
  setDisclaimer(r.disclaimer);
  const observed = r.findings.filter((f) => f.status === "observed");
  const notEval = r.findings.filter((f) => f.status !== "observed");
  const active = r.status === "queued" || r.status === "running";
  const patterns = h("div", { class: "patterns" },
    r.summary.checked_patterns.map((p) => {
      const n = r.summary.observed_by_pattern[p] || 0;
      return h("span", { class: `tag ${n ? "tag-observed" : "tag-plain"}` }, `${patternName(p)}: ${n ? `${n} observed` : "none observed"}`);
    }),
    r.summary.not_checked_patterns.map((p) => h("span", { class: "tag tag-ne" }, `${patternName(p)}: not checked yet`)));
  show(
    h("p", {}, h("a", { href: `#/audit/${id}` }, "Back to the result")),
    h("h1", {}, "Technical record"),
    h("p", { class: "lede" },
      `${r.target.name}${r.scenario ? `, scenario ${r.scenario.id}` : ""}, `, h("span", { class: `status status-${r.status}` }, r.status),
      r.failure_reason ? ` (${r.failure_reason})` : "", `, started ${when(r.created_at)}`),
    active && h("p", { class: "small", role: "status" }, "This audit is still running. The page refreshes until it finishes."),
    failureNote(r),
    h("section", { class: "part", "aria-labelledby": "h-cov" },
      h("h2", { id: "h-cov", style: null }, "What was captured"), track(r)),
    h("section", { class: "part", "aria-labelledby": "h-pat" },
      h("h2", { id: "h-pat" }, "Patterns"), patterns,
      r.summary.partial_devices_have_no_findings &&
        h("p", { class: "small" }, "A device that didn't finish has no findings; its pages weren't all seen.")),
    h("section", { "aria-labelledby": "h-find" },
      h("h2", { id: "h-find" }, `Findings (${observed.length} observed, ${r.summary.reviewed} reviewed)`),
      observed.length || notEval.length
        ? h("div", { class: "findings" }, observed.map((f) => findingCard(f, r)), notEval.map((f) => findingCard(f, r)))
        : h("p", { class: "part" }, active ? "Findings appear when the audit finishes." : "Nothing was observed for the patterns checked.")),
    h("section", { class: "part", "aria-labelledby": "h-guard" },
      h("h2", { id: "h-guard" }, "Safety guard"), guardPanel(r.guard_events)),
  );
  if (active) pollTimer = setTimeout(route, POLL_MS);
}

// ---------- accuracy ----------

const SPLIT_NAMES = {
  dev: "Development scenarios",
  heldout: "Held-out scenarios, batch A",
  heldout_b: "Held-out scenarios, batch B",
  real_world: "Real-world pages",
};
const SPLIT_NOTES = {
  dev: "The detectors were built against these scenarios, so these numbers are expected to be high.",
  heldout: "Scenarios kept aside while the detectors were built. Still from PatternLab, which we wrote.",
  heldout_b: "Written after the newer detectors existed, so weaker evidence than batch A. Also from PatternLab.",
  real_world: "Not measured. Real pages have no ground truth here.",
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
  return h("table", {},
    h("thead", {}, h("tr", {},
      ["Pattern", "Found (TP)", "Missed (FN)", "False alarms (FP)", "Correctly clear (TN)",
       "Precision", "Recall", "Scenarios found", "False-alarm rate", "Not evaluated"].map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, Object.entries(s.per_pattern).map(([p, m]) => h("tr", {},
      h("td", {}, patternName(p)), h("td", {}, String(m.TP)), h("td", {}, String(m.FN)),
      h("td", {}, String(m.FP)), h("td", {}, String(m.TN)), h("td", {}, pct(m.precision)),
      h("td", {}, m.TP + m.FN ? pct(m.recall) : "no cases"), h("td", {}, perScenario(m)), h("td", {}, pct(m.fp_rate)),
      h("td", {}, pct(m.not_evaluated_rate))))));
}

const PLAIN_CHECKS = {
  drip_pricing: "Fees that show up late", basket_sneaking: "Extras added for you",
  false_urgency: "Countdown timers", confirm_shaming: "Wording that pressures you",
  false_discount: "Discount claims", forced_action: "Sign-ups you must accept",
  subscription_trap: "Cancelling a plan", countdown: "Countdown timers",
};

function scoreTable(caption, unit, patterns) {
  return h("table", {}, h("caption", { class: "sr" }, caption),
    h("thead", {}, h("tr", {}, ["What it looks for", "Found", "False alarms"].map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, Object.entries(patterns).map(([p, m]) => h("tr", {},
      h("th", { scope: "row" }, PLAIN_CHECKS[p] || p),
      h("td", {}, `${m.found} of ${m.positive}`),
      h("td", {}, `${m.false_alarms} in ${m.negative} ${unit}`)))));
}

async function renderAccuracy() {
  show(h("p", { class: "muted" }, "Loading…"));
  let sum, data;
  try {
    [sum, data] = await Promise.all([fetch("accuracy.json").then((r) => { if (!r.ok) throw new Error("missing"); return r.json(); }), api("/v1/evaluations")]);
  } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  const w = Object.values(sum.wording.patterns);
  const found = w.reduce((n, m) => n + m.found, 0), of = w.reduce((n, m) => n + m.positive, 0);
  const stored = Object.entries(data.splits).filter(([, s]) => s);
  show(h("h1", {}, "How accurate is it?"),
    h("p", { class: "lede" }, "Good on the demo shops, decent on real shop wording, and not yet measured on real shops."),
    h("section", { "aria-labelledby": "h-word" },
      h("h2", { id: "h-word" }, `On real shop wording, it found ${found} of ${of}`),
      h("p", {}, "The fairest test we have. University researchers collected these sentences from real shops and labelled them. Nobody here read this half before testing. The shops are English-language, from 2018 and 2019."),
      scoreTable("Results on real shop wording", "other sentences", sum.wording.patterns)),
    h("section", { "aria-labelledby": "h-demo" },
      h("h2", { id: "h-demo" }, `On our ${sum.demo.shops} demo shops, it found every trick`),
      h("p", {}, "Expect this to look perfect. We built both the shops and the checks, so it only shows that nothing is broken."),
      scoreTable("Results on demo shops", "shops", sum.demo.patterns)),
    h("section", { "aria-labelledby": "h-real" },
      h("h2", { id: "h-real" }, "On real shops, nobody knows yet"),
      h("p", {}, "No real shop has been checked, so there is no number to give.")),
    h("p", { class: "muted" }, `Last tested on ${day(sum.demo.date)}, version ${sum.demo.detector} of the checks.`),
    stored.length > 0 && h("details", { class: "more" }, h("summary", {}, "Full test results"),
      h("p", { class: "small" }, "One table per kind of data. They are never combined into one number."),
      stored.map(([split, s]) => h("section", { class: "part wide", "aria-labelledby": `h-${split}` },
        h("h2", { id: `h-${split}` }, SPLIT_NAMES[split] || split),
        h("p", { class: "small" }, SPLIT_NOTES[split] || ""),
        h("p", { class: "small" }, `${s.scenarios} scenarios on ${s.devices.length} devices, detector ${s.detector_version}, run ${when(s.created_at)}.`),
        evalTable(s)))));
}

// ---------- evidence drawer ----------

async function evidenceSlip(e) {
  const p = e.payload || {};
  const lines = [];
  if (p.text) lines.push(h("p", {}, `“${p.text}”`));
  const where = [p.device && deviceName(p.device), p.stage && stageName(p.stage)].filter(Boolean).join(", ");
  if (where) lines.push(h("p", { class: "small" }, where));
  if (e.kind === "screenshot_crop") {
    const box = h("div", {}, h("p", { class: "small" }, "Loading image…"));
    lines.unshift(box);
    if (e.image) {
      try {
        const res = await api(e.image, { raw: true });
        const url = URL.createObjectURL(await res.blob());
        blobUrls.push(url);
        box.replaceChildren(h("img", { src: url, alt: `Screenshot of ${p.what ? p.what.replaceAll("_", " ") : "the element"}${p.text ? `: ${p.text}` : ""}` }));
      } catch (err) {
        box.replaceChildren(h("p", { class: "error" }, explainError(err)));
      }
    } else {
      box.replaceChildren(h("p", { class: "small" }, "The image has expired and was deleted. Its record and hash remain."));
    }
    lines.push(h("p", { class: "hash" }, `SHA-256 ${e.sha256}`));
  } else if (e.kind === "timer_probe") {
    const pr = p.probe || {};
    lines.push(h("dl", { class: "facts" },
      Object.entries(pr).map(([k, v]) => [h("dt", {}, k.replaceAll("_", " ")), h("dd", {}, v === null ? "—" : String(v))])));
  } else {
    const keep = Object.entries(p).filter(([k]) => !["device", "stage", "text"].includes(k));
    if (keep.length) lines.push(h("dl", { class: "facts" },
      keep.map(([k, v]) => k === "amount_paise" && typeof v === "number"
        ? [h("dt", {}, "amount"), h("dd", {}, rupees(v))]
        : [h("dt", {}, k.replaceAll("_", " ")), h("dd", {}, typeof v === "object" ? JSON.stringify(v) : String(v))])));
  }
  const title = { screenshot_crop: "Screenshot crop", dom_extract: "Page record", timer_probe: "Timer test" }[e.kind] || e.kind;
  return h("div", { class: "slip" }, h("h3", {}, title), lines);
}

function reviewForm(f) {
  const note = h("textarea", { id: "note", maxlength: 2000 });
  const err = h("p", { class: "error", role: "alert" });
  const buttons = DECISIONS.map(([value, label]) => h("button", {
    type: "button", class: "secondary decision", "aria-pressed": f.review_status === value ? "true" : "false",
    onclick: async (ev) => {
      for (const b of buttons) b.disabled = true;
      err.textContent = "";
      try {
        await api(`/v1/findings/${f.finding_id.replace(/^fnd_/, "")}/reviews`, {
          method: "POST", body: { decision: value, note: note.value || null },
        });
        toast("Review saved");
        closeDrawer();
        route();
      } catch (ex) {
        if (ex.status !== 401) err.textContent = explainError(ex);
        for (const b of buttons) b.disabled = false;
        ev.target.focus();
      }
    },
  }, label));
  const history = f.reviews.length
    ? h("ol", { class: "history" }, f.reviews.map((r) =>
        h("li", {}, `${DECISION_NAMES[r.decision]} — ${r.reviewer}, ${when(r.created_at)}${r.note ? `: ${r.note}` : ""}`)))
    : h("p", { class: "small" }, "No reviews yet.");
  return h("section", { "aria-labelledby": "h-review" },
    h("h2", { id: "h-review" }, "Your review"),
    h("p", { class: "small" }, "A review records your judgement of the evidence. It doesn't change the finding."),
    h("label", { for: "note" }, "Note (optional)"), note,
    h("div", { class: "decisions" }, buttons), err,
    h("h3", { style: null }, "History"), history);
}

let drawerOpener = null;

async function openDrawer(f) {
  releaseBlobs();
  drawerOpener = document.activeElement;
  const close = h("button", { type: "button", class: "secondary", onclick: () => closeDrawer(true) }, "Close");
  const slips = h("div", {}, h("p", { class: "small" }, "Loading evidence…"));
  drawer.replaceChildren(...present([
    h("div", { class: "drawer-head" }, h("h2", { style: null }, f.title), close),
    h("p", { class: "small" }, `${deviceName(f.device)}, ${stageName(f.stage)}, confidence ${f.confidence}`),
    f.confidence_basis?.length && h("p", { class: "small" }, `Confidence basis: ${f.confidence_basis.join(", ")}`),
    slips, reviewForm(f)]));
  drawer.hidden = false;
  close.focus();
  const ordered = [...f.evidence].sort((a, b) => (a.kind === "screenshot_crop" ? -1 : 0) - (b.kind === "screenshot_crop" ? -1 : 0));
  slips.replaceChildren(...(ordered.length ? await Promise.all(ordered.map(evidenceSlip)) : [h("p", {}, "No evidence records.")]));
}

function releaseBlobs() {
  for (const u of blobUrls) URL.revokeObjectURL(u);
  blobUrls = [];
}

// restoreFocus: when the person closes the drawer, put them back where they were.
function closeDrawer(restoreFocus = false) {
  const was = !drawer.hidden;
  releaseBlobs();
  drawer.hidden = true;
  drawer.replaceChildren();
  if (restoreFocus === true && was) {
    if (drawerOpener && drawerOpener.isConnected) drawerOpener.focus(); else main.focus();
  }
  drawerOpener = null;
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !drawer.hidden) closeDrawer(true); });
document.getElementById("skip").addEventListener("click", (e) => { e.preventDefault(); main.focus(); });

// ---------- routing ----------

function setDisclaimer(text) {
  if (text) document.getElementById("disclaimer").textContent = text;
}

function stopPolling() {
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = null;
}

function route() {
  stopPolling();
  if (!sessionStorage.getItem(TOKEN_KEY)) { renderSignIn(); return; }
  document.getElementById("nav").hidden = false;
  const hash = location.hash || "#/";
  for (const a of document.querySelectorAll("#nav a")) {
    if (a.getAttribute("href") === hash) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const m = hash.match(/^#\/audit\/([0-9a-fA-F-]{36})$/);
  const rec = hash.match(/^#\/audit\/([0-9a-fA-F-]{36})\/record$/);
  if (rec) { if (drawer.hidden) renderRecord(rec[1]); else pollTimer = setTimeout(route, POLL_MS); return; }
  closeDrawer();
  if (m) renderAudit(m[1]);
  else if (hash === "#/checks") renderChecks();
  else if (hash === "#/accuracy") renderAccuracy();
  else renderHome();
}

document.getElementById("sign-out").addEventListener("click", () => {
  sessionStorage.removeItem(TOKEN_KEY);
  location.hash = "#/";
  renderSignIn("Signed out.");
});
window.addEventListener("hashchange", () => { closeDrawer(); route(); });
route();
