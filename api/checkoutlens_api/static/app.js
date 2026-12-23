// CheckoutLens dashboard (Phase 7). No dependencies, no build step.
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
const DEVICE_NAMES = { desktop_1366: "Desktop (1366 px)", mobile_390: "Mobile (390 px)" };
const POLL_MS = 3000;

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
  main.replaceChildren(...present(nodes));
  main.focus();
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
  let reason = "the reason was not recorded";
  const g = why.match(/guard: (\w+)/);
  if (g) reason = `the safety guard stopped it: ${GUARD_NOTES[g[1]] || g[1]}`;
  else if (why.includes("captcha")) reason = "the page showed a CAPTCHA, which automated audits never attempt";
  else if (why.includes("auth_wall")) reason = "the page asked for a sign-in, and automated audits never sign in";
  else if (why.includes("timeout") || why.includes("Timeout")) reason = "it took longer than the time allowed";
  else if (why.includes("access_denied")) reason = "this target is not enabled for automated audits";
  else if (why.includes("scenario not available")) reason = "that scenario is not available";
  else if (why) reason = "an error stopped it (see the status line above)";
  return h("section", { class: "panel", role: "status", "aria-labelledby": "h-fail" },
    h("h2", { id: "h-fail" }, r.status === "partial" ? "This audit did not finish on every device" : "This audit did not finish"),
    h("p", {}, `It stopped early because ${reason}.`),
    h("p", { class: "small" }, "A device that did not finish has no findings, because its pages were not all seen. The pages that were captured are listed under “What was captured”. Starting a new audit is safe; nothing was submitted."));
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
    if (!signingIn) renderSignIn("Your session ended. Enter the admin token again.");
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
  return h("div", { class: "panel" }, h("p", { class: "error" }, explainError(err)));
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
  document.getElementById("sign-out").hidden = true;
  const input = h("input", { id: "token", type: "password", autocomplete: "off", required: true,
                             minlength: 32, spellcheck: "false" });
  const err = h("p", { class: "error", role: "alert" }, message || "");
  const form = h("form", {
    class: "panel form-row",
    onsubmit: async (e) => {
      e.preventDefault();
      sessionStorage.setItem(TOKEN_KEY, input.value.trim());
      try {
        await api("/v1/audits?limit=1", { signingIn: true });
        document.getElementById("sign-out").hidden = false;
        route();
      } catch (ex) {
        if (!(ex instanceof ApiError && ex.status === 401)) err.textContent = explainError(ex);
        else err.textContent = "That token wasn't accepted.";
      }
    },
  },
    h("h1", {}, "Sign in"),
    h("p", { class: "lede" }, "Enter the admin token set in CL_ADMIN_TOKEN. It stays in this browser tab only."),
    h("label", { for: "token" }, "Admin token"), input,
    h("div", {}, h("button", { type: "submit" }, "Sign in")), err);
  show(form);
  input.focus();
}

// ---------- audit list ----------

async function renderAudits() {
  show(h("p", { class: "small" }, "Loading audits…"));
  let data;
  try { data = await api("/v1/audits?limit=100"); } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  setDisclaimer(data.disclaimer);
  const rows = data.audits.map((a) => h("tr", {},
    h("td", {}, h("a", { href: `#/audit/${a.audit_id}` }, a.scenario_id || a.journey_id)),
    h("td", {}, a.target_id),
    h("td", { class: "hide-sm" }, a.devices.map(deviceName).join(", ")),
    h("td", {}, h("span", { class: `status status-${a.status}` }, a.status)),
    h("td", {}, String(a.observed)),
    h("td", { class: "hide-sm" }, String(a.guard_events)),
    h("td", { class: "hide-sm" }, when(a.created_at))));
  const table = rows.length
    ? h("table", {},
        h("thead", {}, h("tr", {},
          h("th", { scope: "col" }, "Scenario"), h("th", { scope: "col" }, "Target"),
          h("th", { scope: "col", class: "hide-sm" }, "Devices"), h("th", { scope: "col" }, "Status"),
          h("th", { scope: "col" }, "Observed"), h("th", { scope: "col", class: "hide-sm" }, "Guard events"),
          h("th", { scope: "col", class: "hide-sm" }, "Started"))),
        h("tbody", {}, rows))
    : h("p", { class: "empty" }, "No audits yet. ", h("a", { href: "#/new" }, "Run a PatternLab audit"), " to see one here.");
  show(h("h1", {}, "Audits"),
       h("p", { class: "lede" }, "Each audit drives a scripted checkout up to the order summary and records what it saw. Nothing is ordered or paid."),
       h("div", { class: "panel" }, table));
  if (data.audits.some((a) => a.status === "queued" || a.status === "running")) {
    pollTimer = setTimeout(route, POLL_MS);
  }
}

// ---------- start a PatternLab audit ----------

async function renderNew() {
  show(h("p", { class: "small" }, "Loading PatternLab scenarios…"));
  let targets, scenarios;
  try {
    [targets, scenarios] = await Promise.all([api("/v1/targets"), api("/v1/patternlab/scenarios")]);
  } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  const usable = targets.targets.filter((t) => t.can_audit);
  if (!usable.length) {
    show(h("h1", {}, "Run a PatternLab audit"),
         h("div", { class: "panel" }, h("p", {}, "No PatternLab target is enabled. Add and enable one in the database, then come back.")));
    return;
  }
  const target = h("select", { id: "target", required: true },
    usable.map((t) => h("option", { value: t.id }, `${t.name} (${t.id})`)));
  const summary = (s) => {
    const on = Object.entries(s.patterns).filter(([, v]) => v !== "off")
      .map(([p, v]) => `${patternName(p)}${v === "on" ? "" : ` (${v})`}`);
    return on.length ? on.join(", ") : "clean store";
  };
  const scenario = h("select", { id: "scenario", required: true },
    scenarios.scenarios.map((s) => h("option", { value: s.id }, `${s.name} — ${summary(s)}`)));
  const devices = Object.keys(DEVICE_NAMES).map((d) =>
    h("label", { class: "check" }, h("input", { type: "checkbox", name: "device", value: d, checked: true }), deviceName(d)));
  const err = h("p", { class: "error", role: "alert" });
  const submit = h("button", { type: "submit" }, "Start audit");
  const form = h("form", {
    class: "panel form-row",
    onsubmit: async (e) => {
      e.preventDefault();
      const chosen = [...form.querySelectorAll("input[name=device]:checked")].map((i) => i.value);
      if (!chosen.length) { err.textContent = "Choose at least one device."; return; }
      submit.disabled = true;
      err.textContent = "";
      try {
        const r = await api("/v1/audits", {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID().replaceAll("-", "") },
          body: { target_id: target.value, scenario_id: scenario.value, devices: chosen },
        });
        toast("Audit queued");
        location.hash = `#/audit/${r.audit_id}`;
      } catch (ex) {
        if (ex.status !== 401) err.textContent = explainError(ex);
        submit.disabled = false;
      }
    },
  },
    h("label", { for: "target" }, "Target"), target,
    h("label", { for: "scenario" }, "Scenario"), scenario,
    h("p", { class: "small" }, "Development scenarios only. Held-out scenarios are kept for evaluation and can't be run from here."),
    h("fieldset", {}, h("legend", {}, "Devices"), devices),
    h("div", {}, submit), err);
  show(h("h1", {}, "Run a PatternLab audit"),
       h("p", { class: "lede" }, "The worker opens PatternLab in a guarded browser, follows the checkout to the order summary and stops there."),
       form);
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

async function renderAudit(id) {
  show(h("p", { class: "small" }, "Loading report…"));
  let r;
  try { r = await api(`/v1/audits/${encodeURIComponent(id)}/report`); }
  catch (e) { if (e.status !== 401) show(h("p", {}, h("a", { href: "#/" }, "All audits")), errorPanel(e)); return; }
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
    h("p", {}, h("a", { href: "#/" }, "All audits")),
    h("h1", {}, r.scenario ? `Audit of scenario ${r.scenario.id}` : `Audit ${r.audit_id}`),
    h("p", { class: "lede" },
      `${r.target.name}, `, h("span", { class: `status status-${r.status}` }, r.status),
      r.failure_reason ? ` (${r.failure_reason})` : "", `, started ${when(r.created_at)}`),
    active && h("p", { class: "small", role: "status" }, "This audit is still running. The page refreshes until it finishes."),
    failureNote(r),
    h("section", { class: "panel", "aria-labelledby": "h-cov" },
      h("h2", { id: "h-cov", style: null }, "What was captured"), track(r)),
    h("section", { class: "panel", "aria-labelledby": "h-pat" },
      h("h2", { id: "h-pat" }, "Patterns"), patterns,
      r.summary.partial_devices_have_no_findings &&
        h("p", { class: "small" }, "A device that didn't finish has no findings; its pages weren't all seen.")),
    h("section", { "aria-labelledby": "h-find" },
      h("h2", { id: "h-find" }, `Findings (${observed.length} observed, ${r.summary.reviewed} reviewed)`),
      observed.length || notEval.length
        ? h("div", { class: "findings" }, observed.map((f) => findingCard(f, r)), notEval.map((f) => findingCard(f, r)))
        : h("p", { class: "panel" }, active ? "Findings appear when the audit finishes." : "Nothing was observed for the patterns checked.")),
    h("section", { class: "panel", "aria-labelledby": "h-guard" },
      h("h2", { id: "h-guard" }, "Safety guard"), guardPanel(r.guard_events)),
  );
  if (active) pollTimer = setTimeout(route, POLL_MS);
}

// ---------- evaluation ----------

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

async function renderEvaluation() {
  show(h("p", { class: "small" }, "Loading evaluation…"));
  let data;
  try { data = await api("/v1/evaluations"); } catch (e) { if (e.status !== 401) show(errorPanel(e)); return; }
  const sections = Object.entries(data.splits).map(([split, s]) => h("section", { class: "panel", "aria-labelledby": `h-${split}` },
    h("h2", { id: `h-${split}` }, SPLIT_NAMES[split] || split),
    h("p", { class: "small" }, SPLIT_NOTES[split] || ""),
    s ? [h("p", { class: "small" }, `${s.scenarios} scenarios on ${s.devices.length} devices, detector ${s.detector_version}, run ${when(s.created_at)}.`),
         evalTable(s),
         s.errors.length ? h("p", {}, `${s.errors.length} case(s) scored wrong; see the stored results for details.`) : h("p", {}, "No case was scored wrong.")]
      : h("p", {}, split === "real_world" ? "" : "No evaluation stored yet.")));
  show(h("h1", {}, "Evaluation"),
       h("p", { class: "lede" }, "How the detectors score against PatternLab's ground truth, one table per kind of data. They are never combined into one number, and none of them measures accuracy on real websites."),
       sections);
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
  document.getElementById("sign-out").hidden = false;
  const hash = location.hash || "#/";
  const m = hash.match(/^#\/audit\/([0-9a-fA-F-]{36})$/);
  if (m) { if (drawer.hidden) renderAudit(m[1]); else pollTimer = setTimeout(route, POLL_MS); return; }
  closeDrawer();
  if (hash === "#/new") renderNew();
  else if (hash === "#/evaluation") renderEvaluation();
  else renderAudits();
}

document.getElementById("sign-out").addEventListener("click", () => {
  sessionStorage.removeItem(TOKEN_KEY);
  location.hash = "#/";
  renderSignIn("Signed out.");
});
window.addEventListener("hashchange", () => { closeDrawer(); route(); });
route();
