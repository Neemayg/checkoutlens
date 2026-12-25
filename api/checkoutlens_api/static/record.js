// A demo shop's check: progress while it runs, the result, the technical record and its evidence.

import { DECISIONS, DECISION_NAMES, DEVICE_NAMES, POLL_MS, api, beforeLeaving, deviceName, errorPanel,
         explainError, h, here, loading, main, patternName, present, rupees, setDisclaimer, show, stageName,
         state, toast, when } from "./lib.js";

const drawer = document.getElementById("drawer");
let blobUrls = [];
let again = () => {};               // reloads the current page; set by the router
export const setReload = (fn) => { again = fn; };
export const drawerOpen = () => !drawer.hidden;
const framed = (...nodes) => show(h("div", { class: "page" }, nodes));
const later = (ms) => { clearTimeout(state.poll); state.poll = setTimeout(again, ms); };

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

export function outcome(a) {
  if (a.status === "queued") return "Waiting to start";
  if (a.status === "running") return "Checking now";
  if (a.status === "failed") return "Couldn't finish";
  const n = a.concerns ?? a.observed;
  const text = n ? `${n} ${n === 1 ? "thing" : "things"} to look at` : a.unsure ? "Couldn't check everything" : "Nothing unexpected";
  return a.status === "partial" ? `${text}, not every screen finished` : text;
}

export function checkList(audits) {
  return h("ul", { class: "checks" }, audits.map((a) => h("li", {},
    h("a", { href: `#/audit/${a.audit_id}` }, a.title || a.scenario_id || a.journey_id),
    h("span", { class: a.status === "succeeded" && (a.concerns ?? a.observed) ? "found" : "muted" }, outcome(a)),
    h("span", { class: "muted when" }, when(a.created_at)))));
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

export async function renderAudit(id) {
  const still = here();
  let s;
  if (!main.querySelector(".runs")) loading();
  try { s = await api(`/v1/audits/${encodeURIComponent(id)}/story`); }
  catch (e) { if (still() && e.status !== 401) show(errorPanel(e)); return; }
  if (!still()) return;
  setDisclaimer(s.disclaimer);
  if (s.status === "queued" || s.status === "running") {
    const key = `${id}|${s.status}|${JSON.stringify(s.progress)}`;
    if (key !== shownProgress || !main.querySelector(".runs")) {
      const first = !main.querySelector(".runs");
      if (first) framed(runningView(s)); else main.replaceChildren(h("div", { class: "page" }, runningView(s)));
      shownProgress = key;
    }
    later(POLL_MS);
    return;
  }
  const holder = h("div", {});
  const first = "desktop_1366" in s.views ? "desktop_1366" : Object.keys(s.views)[0];
  holder.replaceChildren(...present([first && resultBody(s, first)]));
  framed(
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
    h("p", { class: "after" }, h("a", { href: "#/demo" }, "Check another demo shop"), h("a", { href: `#/audit/${id}/record` }, "Technical record and review")),
  );
  beforeLeaving(releasePictures);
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

export async function renderRecord(id) {
  const still = here();
  loading();
  let r;
  try { r = await api(`/v1/audits/${encodeURIComponent(id)}/report`); }
  catch (e) { if (still() && e.status !== 401) framed(h("p", {}, h("a", { href: "#/past" }, "Past checks")), errorPanel(e)); return; }
  if (!still()) return;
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
  framed(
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
  if (active) later(POLL_MS);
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
        again();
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
export function closeDrawer(restoreFocus = false) {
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

