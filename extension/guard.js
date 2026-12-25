// Runs once in the shop's page, before anything is read. It answers with a reason not to read the
// page, or "". It looks at what fields are called and never at what is in them.
(() => {
  const words = (s) => String(s || "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_\-./:[\]\s]+/g, " ").toLowerCase().trim();
  const CARD = /\bcard ?(?:no\b|num|holder)|\bname on (?:the )?card\b|\bcc ?(?:num|name|exp|csc|cvc)|\b(?:credit|debit) card\b|\bcvv|\bcvc|\bcsc\b|\bsecurity code\b|\bexpiry\b|\bexp (?:date|month|year)\b|\bupi\b|\bvpa\b|\bnet ?banking\b|\bifsc\b|\biban\b|\baccount number\b/;
  const NOT_PAYING = /\bgift\b|\bvoucher\b|\bloyalty\b|\bmembership\b/;
  const CODE = /\botp\b|\bone ?time ?(?:pass|code|pin)|\bverification code\b/;
  const PAY_RADIO = /\b(?:credit|debit)\b.{0,12}\bcard|\bupi\b|\bnet ?banking\b|\bcash on delivery\b/;
  const PAY_PATH = /^(?:payments?|pay|pay ?now|select ?payment|payment ?(?:options?|methods?|mode|page|select))$/;
  const PAY_TITLE = /^(?:payments?|pay now|payment (?:options?|methods?|mode)|(?:select|choose|enter|add) (?:a |your )?payment\b.*)\s*(?:$|[(|·–,-])/;
  const PAY_FRAME = /razorpay|juspay|payu\b|paytm|phonepe|billdesk|ccavenue|cashfree|stripe|braintree|paypal|adyen|\bcard\b|\bcvv\b|\bpayment\b/;
  const ROBOT = /robot check|are you (?:a )?(?:human|robot)|verify (?:that )?you|just a moment|access denied|unusual traffic|\bcaptcha\b/;

  const shown = (el) => {
    if (el.checkVisibility && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const fields = [], frames = [];
  const look = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (el.shadowRoot) look(el.shadowRoot);
      if (el.matches("input, select, textarea, [contenteditable], [role=textbox]")) fields.push(el);
      else if (el.tagName === "IFRAME") frames.push(el);
    }
  };
  look(document);

  const called = (el) => {
    const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean).map((id) => document.getElementById(id));
    const labels = [...(el.labels || []), ...by].filter(Boolean).map((l) => l.textContent.slice(0, 120));
    return words(["name", "id", "placeholder", "aria-label", "autocomplete", "title"].map((a) => el.getAttribute(a)).concat(labels).join(" "));
  };
  const found = new Set();
  for (const el of fields) {
    const type = (el.getAttribute("type") || "").toLowerCase(), name = called(el);
    if (["hidden", "submit", "button", "reset", "image", "checkbox"].includes(type)) continue;
    if (type === "radio") { if (PAY_RADIO.test(name)) found.add("payment"); continue; }
    if (CARD.test(name) && !NOT_PAYING.test(name)) found.add("payment");
    if (CODE.test(name)) found.add("code");
    if (type === "password" && shown(el)) found.add("password");
    if (/\bcaptcha\b/.test(name) && shown(el)) found.add("robot");
    // Writing inside the page's own text (a rich text box, a note filled in by the shop) can't be
    // told apart from the shop's words, so such a page isn't read at all.
    const inPage = el.tagName === "TEXTAREA" || (!["INPUT", "SELECT"].includes(el.tagName) && el.getAttribute("contenteditable") !== "false");
    if (inPage && shown(el) && el.textContent.trim()) found.add("typed");
  }
  for (const el of frames) {
    if (!shown(el)) continue;
    const r = el.getBoundingClientRect();
    let from = "";
    try { const u = new URL(el.src); from = u.hostname + " " + u.pathname; } catch { /* no address */ }
    const about = words([from, el.title, el.name].join(" "));
    if (r.width >= 40 && r.height >= 16 && PAY_FRAME.test(about)) found.add("payment");
    if (r.width >= 280 && /captcha|challenge/.test(about)) found.add("robot");
  }
  const titles = [document.title, ...[...document.querySelectorAll("h1")].filter(shown).map((e) => e.textContent)].map((t) => t.replace(/\s+/g, " ").trim().toLowerCase());
  if (location.pathname.split("/").some((p) => PAY_PATH.test(words(p))) || titles.some((t) => PAY_TITLE.test(t))) found.add("payment");
  if (titles.some((t) => ROBOT.test(t))) found.add("robot");
  return ["payment", "code", "password", "robot", "typed"].find((r) => found.has(r)) || "";
})();
