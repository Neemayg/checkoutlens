// From everything the reading script returns, keep what the rules allow and drop the rest: only
// what is visible, no addresses of links or forms, no picture, no names from the page's header.

const cut = (s, n) => String(s || "").slice(0, n);
const MONEY = /(?:₹|Rs\.?|INR)\s*\d|\d\s*\/-/;
const ABOUT_YOU = /\bdeliver(?:ing|ed|y)?\s+to\b|\bship(?:ping)?\s+to\b|(?<!\d)\d{6}(?!\d)|@/i;
const TOTAL = /\btotal\b|\bpayable\b|\bto pay\b|कुल/i;
const NOT_TOTAL = /\bsub ?-?total\b|\bitems? total\b|\bmrp\b/i;
const ONLY_PRICE = /^\s*(?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d{1,2})?\s*(?:\/-)?\s*$/i;
const CART = /\b(?:cart|bag|basket)\b|कार्ट/i;

export function shape(dom) {
  const seen = (list) => (list || []).filter((x) => x.visible);
  const h1 = seen(dom.headings).find((x) => x.level === 1);
  const controls = seen(dom.controls), group = {};
  for (const c of controls) if (c.section && ["button", "link"].includes(c.role)) group[c.section] = (group[c.section] || 0) + 1;
  // Boxes; choices offered side by side in one named part of the page; and switched-off buttons.
  const wanted = (c) => c.name && (["checkbox", "switch"].includes(c.role)
    || (["button", "link"].includes(c.role) && ((c.section && group[c.section] >= 2 && group[c.section] <= 6) || (c.role === "button" && c.disabled))));
  const texts = [...seen(dom.multi_amount_texts), ...seen(dom.fee_texts)].map((x) => x.text)
    .filter((t) => t.length <= 300 && MONEY.test(t) && !ABOUT_YOU.test(t));
  return {
    heading: cut(h1 && h1.text, 200),
    amounts: seen(dom.amounts).slice(0, 400).map((a) => ({ amount_text: cut(a.amount_text, 200), label: cut(a.label, 300), row_text: cut(a.row_text, 400), section: cut(a.section, 200), struck: a.struck, has_control: a.has_control })),
    controls: controls.filter(wanted).slice(0, 100).map((c) => ({ role: c.role, name: cut(c.name, 300), section: cut(c.section, 200), checked: c.checked, disabled: c.disabled, required: c.required })),
    timers: seen(dom.timers).slice(0, 20).map((t) => ({ text: cut(t.text, 200), context: cut(t.context, 200) })),
    pictures: seen(dom.image_rows).slice(0, 50).map((p) => ({ label: cut(p.label, 100) })),
    texts: [...new Set(texts)].slice(0, 60),
    unread: dom.unread_regions > 0,
  };
}

// What to call a page in the panel, and the one amount worth showing beside it.
export function describe(page) {
  // A total is a row that is only a price, called a total. An "Update total" button beside a paid
  // extra is neither.
  const isTotal = (a) => {
    const name = a.label || a.amount_text;
    return !a.struck && !a.has_control && TOTAL.test(name) && !NOT_TOTAL.test(name) && !/\bupdate\b/i.test(name)
      && (!a.label || ONLY_PRICE.test(a.amount_text));
  };
  const total = page.amounts.filter(isTotal).pop();
  const price = (t) => (t.match(/(?:₹|Rs\.?|INR)\s*[\d,]+(?:\.\d{1,2})?|[\d,]+(?:\.\d{1,2})?\s*\/-/) || [""])[0];
  if (total) return { bill: true, name: CART.test(page.heading) ? "Cart" : "Bill", amount: price(total.amount_text) };
  const own = page.amounts.filter((a) => !a.struck && a.section === page.heading);
  return { bill: false, name: page.heading || "Product page", amount: own.length === 1 ? price(own[0].amount_text) : "" };
}
