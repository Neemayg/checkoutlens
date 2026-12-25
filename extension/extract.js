// CheckoutLens DOM extract (architecture: "DOM extract hooks"). A fixed,
// reviewed script owned by the runner (journeys can't run JavaScript). It
// returns structure only: amounts with their row labels, controls, timer
// texts and offer sections. It never reads input, select or textarea values;
// the runner redacts every text it returns before anything is stored.
(() => {
  // Same rules as checkoutlens_extract.money: "free" counts only in capitals or as a last word.
  const MONEY = /(?:₹|Rs\.?|INR)\s*\d(?:[\d,]*\d)?(?:\.\d{1,2})?|\d(?:[\d,]*\d)?(?:\.\d{1,2})?\s*\/-|\bFREE\b|मुफ़्त|मुफ्त|फ्री|\b[Ff]ree\s*$/g;
  const TIMER = /(?<![\d:.])\d{1,2}\s?:\s?\d{2}(?!\d)/;
  // Unit-style remaining time: with remaining-time wording ("ends in 2h 15m", "3 hrs left"), or
  // in the shape of a running countdown ("00 Days 02 Hrs 26 Mins", "29 minutes :07 seconds").
  // Delivery estimates and policy periods ("delivery in 3 days") have neither.
  const UNIT = "\\d+\\s*:?\\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])";
  const UNIT_TIMER = new RegExp("\\b(?:ends?|ending|expires?|expiring)\\s+in\\b[^.]{0,40}\\d|" +
    UNIT + "[^.]{0,12}\\b(?:left|remaining)\\b|\\btime left\\b[^.]{0,20}\\d", "i");
  const UNIT_ALL = /(?<!\d)\d+\s*:?\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])/gi;
  const unitShape = (t) => {
    const k = new Set([...t.matchAll(UNIT_ALL)].map((m) => m[1][0].toLowerCase()));
    return k.size >= 3 || (k.size === 2 && k.has("s"));
  };
  const isTimer = (t) => TIMER.test(t) || (t.length <= 200 && (UNIT_TIMER.test(t) || unitShape(t)));
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "INPUT", "SELECT", "TEXTAREA", "SVG"]);
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  // Text of an element: its text nodes, skipping scripts, styles and templates
  // (form fields have no text nodes, so their values are never read).
  const cache = new Map();
  const text = (el) => {
    if (cache.has(el)) return cache.get(el);
    const parts = [];
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => n.parentElement && n.parentElement.closest("script, style, noscript, template")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    for (let n = walk.nextNode(); n; n = walk.nextNode()) parts.push(n.nodeValue);
    const t = norm(parts.join(""));
    cache.set(el, t);
    return t;
  };
  const count = (s) => (s.match(MONEY) || []).length;
  const visible = (el) => {
    if (!(el instanceof Element)) return false;
    if (el.checkVisibility && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return [Math.round(r.x + scrollX), Math.round(r.y + scrollY), Math.round(r.width), Math.round(r.height)];
  };
  const struck = (el, stop) => {
    for (let e = el; e && e !== stop.parentElement; e = e.parentElement) {
      if (["S", "DEL", "STRIKE"].includes(e.tagName)) return true;
      if (getComputedStyle(e).textDecorationLine.includes("line-through")) return true;
    }
    return false;
  };
  // Name of the nearest named container (aria-label, or its first heading).
  const SECTIONS = "section, [role=region], [role=group], form, article, aside, dialog, details, fieldset, table, dl";
  const section = (el) => {
    for (let s = el.closest(SECTIONS); s; s = s.parentElement && s.parentElement.closest(SECTIONS)) {
      const h = s.querySelector("h1, h2, h3, h4, summary, legend, caption");
      const name = norm(s.getAttribute("aria-label") || (h ? h.textContent : ""));
      if (name) return name;
    }
    return "";
  };
  const all = [...document.body.querySelectorAll("*")].filter((e) => !SKIP.has(e.tagName) && !e.closest("svg"));

  // Amounts: the smallest element whose text holds an amount that no child holds
  // whole (so a price split across spans is still found).
  const amounts = [], multi = [];
  for (const el of all) {
    const t = text(el);
    const n = count(t);
    if (!n || [...el.children].some((c) => !SKIP.has(c.tagName) && count(text(c)) > 0)) continue;
    if (n > 1) { multi.push({ text: t, visible: visible(el), section: section(el) }); continue; }
    // The row: the largest ancestor that still holds only this one amount.
    let row = el;
    while (row.parentElement && row.parentElement !== document.body && count(text(row.parentElement)) === 1) {
      row = row.parentElement;
    }
    let label = norm(text(row).replace(t, " "));
    const prev = row.previousElementSibling;
    if (!label && (row.tagName === "DD" || row.getAttribute("role") === "definition")
        && prev && count(text(prev)) === 0) {
      label = text(prev);   // <dt>label</dt><dd>amount</dd>
    }
    amounts.push({
      amount_text: t, label, row_text: text(row), visible: visible(el) && visible(row),
      struck: struck(el, row), row_tag: row.tagName.toLowerCase(), section: section(el),
      in_closed_details: !!el.closest("details:not([open])"), box: box(row),
      has_control: !!row.querySelector("input, button, select, textarea, a[href]") || !!row.closest("label, button, a[href]"),
    });
  }

  // Rows whose amount is drawn as an image: a label next to an image with no text.
  const image_rows = [];
  for (const img of document.body.querySelectorAll("img")) {
    if (norm(img.getAttribute("alt"))) continue;
    let row = img.parentElement;
    while (row && row !== document.body && !text(row)) row = row.parentElement;
    if (row && row !== document.body && count(text(row)) === 0 && text(row).length <= 80) {
      image_rows.push({ label: text(row), visible: visible(img), section: section(img) });
    }
  }

  // Controls. Checked/disabled/required state only; never a field's value.
  const nameOf = (el) => {
    const aria = el.getAttribute("aria-label");
    if (aria) return norm(aria);
    if (el.labels && el.labels.length) return norm([...el.labels].map((l) => l.textContent).join(" "));
    return text(el);
  };
  const controls = [];
  for (const el of document.body.querySelectorAll(
      "input[type=checkbox], input[type=radio], button, a[href], input[type=submit], input[type=button], [role=button], [role=checkbox]")) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    const role = el.getAttribute("role") || (tag === "a" ? "link" : ["checkbox", "radio"].includes(type) ? type : "button");
    const form = el.form || el.closest("form");
    controls.push({
      role, name: nameOf(el), visible: visible(el), section: section(el),
      checked: ["checkbox", "radio"].includes(role) ? !!(el.checked || el.getAttribute("aria-checked") === "true") : null,
      disabled: !!(el.disabled || el.getAttribute("aria-disabled") === "true"),
      required: !!(el.required || el.getAttribute("aria-required") === "true"),
      form_method: form ? (form.getAttribute("method") || "get").toLowerCase() : null,
      form_action: form ? (form.getAttribute("action") || "") : null,
      href: tag === "a" ? el.getAttribute("href") : null,
      box: box(el),
    });
  }

  // Timer-like texts: the smallest element holding a clock-style token.
  const timers = [];
  for (const el of all) {
    const t = text(el);
    if (!isTimer(t) || [...el.children].some((c) => isTimer(text(c)))) continue;
    const ctx = el.parentElement ? text(el.parentElement) : t;
    timers.push({ text: t, context: ctx.slice(0, 200), visible: visible(el), section: section(el),
                  box: box(el) });
  }

  // Fee-related texts (with or without an amount), including hidden ones such as
  // tooltips: the "earlier disclosure" search for drip pricing reads these.
  const FEE = /deliver|shipping|\bfees?\b|charges?|\bgst\b|\btax|handling|platform|convenience|packag|surge|डिलीवरी|शुल्क/i;
  const fee_texts = [];
  for (const el of all) {
    const t = text(el);
    if (!t || t.length > 240 || !FEE.test(t) || [...el.children].some((c) => FEE.test(text(c)))) continue;
    if (el.closest("button, a[href], label, select, option")) continue;
    fee_texts.push({ text: t, visible: visible(el), role: el.getAttribute("role") || "",
                     section: section(el) });
  }

  // Parts of the page this script cannot read: frames, canvases and shadow roots. Reported, so a
  // check that finds nothing beside one can say "not evaluated" (closed shadow roots are not
  // detectable from here).
  let unread_regions = 0;
  for (const el of document.body.querySelectorAll("*")) {
    if (!(el.shadowRoot || el.tagName === "IFRAME" || el.tagName === "CANVAS") || !visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width >= 40 && r.height >= 16) unread_regions += 1;
  }

  const headings = [...document.body.querySelectorAll("h1, h2, h3")].map((h) => ({
    level: Number(h.tagName[1]), text: text(h), visible: visible(h) }));
  return { amounts, multi_amount_texts: multi, image_rows, controls, timers, headings, fee_texts, unread_regions,
           lang: document.documentElement.lang || "",
           // Screenshot pixels per CSS pixel, for cropping evidence from the screenshot.
           dpr: window.devicePixelRatio || 1 };
})()
