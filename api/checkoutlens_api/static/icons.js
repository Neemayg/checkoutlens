// The icons and the mark, drawn for this site: a torn bill, a stack of them, a shop front. One
// line weight, one colour (the text's own). They sit beside words, so screen readers skip them.

const SVG = "http://www.w3.org/2000/svg";
const LINES = {
  bill: ["M6 3h12v17.5l-2-1.6-2 1.6-2-1.6-2 1.6-2-1.6-2 1.6z", "M9 8h6", "M9 12h6"],
  past: ["M8.500 7.500H20v13l-1.900-1.500-1.900 1.500-1.950-1.500-1.900 1.500-1.950-1.500-1.900 1.500z", "M4.500 16.500V3.500H16"],
  shop: ["M4.500 12.500V20.500h15v-8", "M3 9.500l2.200-6h13.600l2.200 6a2.250 2.250 0 0 1-4.500 0 2.250 2.250 0 0 1-4.500 0 2.250 2.250 0 0 1-4.500 0 2.250 2.250 0 0 1-4.500 0z", "M9.500 20.500v-4.500h5v4.500"],
  accuracy: ["M4 4h6.500v6.500H4z", "M13.500 4H20v6.500h-6.500z", "M4 13.500h6.500V20H4z", "M13.500 13.500H20V20h-6.500z"],
  admin: ["M12 11.500a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M4.500 20.500c.7-3.700 3.600-5.500 7.500-5.500s6.800 1.800 7.500 5.500"],
  sun: ["M12 16.500a4.500 4.500 0 1 0 0-9 4.500 4.500 0 0 0 0 9z", "M12 2.200v2", "M12 19.800v2", "M2.200 12h2", "M19.800 12h2", "M5.100 5.100l1.400 1.400", "M17.500 17.500l1.400 1.400", "M5.100 18.900l1.400-1.400", "M17.500 6.500l1.400-1.400"],
  moon: ["M20 14.200A8.300 8.300 0 0 1 9.800 4a8.300 8.300 0 1 0 10.200 10.200z"],
  out: ["M13.500 4H5v16h8.500", "M10 12h11", "M17.500 8.500L21 12l-3.500 3.500"],
  nopay: ["M3 6h18v12H3z", "M3 10h18", "M5 21L19 3"],
  once: ["M5 7h14", "M9 7V4h6v3", "M6.800 7l1 13.500h8.400l1-13.500", "M10.500 11v5.500", "M13.500 11v5.500"],
  mine: ["M5.500 11h13v9.500h-13z", "M8.300 11V7.700a3.700 3.700 0 0 1 7.400 0V11", "M12 14.500v2.500"],
};
const FILLED = { accuracy: "M4 4h6.500v6.500H4z M13.500 4H20v6.500h-6.500z M4 13.500h6.500V20H4z" };

function svg(size, ...shapes) {
  const el = document.createElementNS(SVG, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true", focusable: "false" })) el.setAttribute(k, String(v));
  for (const [cls, d] of shapes) {
    const p = document.createElementNS(SVG, "path");
    p.setAttribute("d", d);
    p.setAttribute("class", cls);
    el.append(p);
  }
  return el;
}

export function icon(name, size = 22) {
  const el = svg(size, ...(FILLED[name] ? [["fill", FILLED[name]]] : []), ...LINES[name].map((d) => ["line", d]));
  el.setAttribute("class", `icon icon-${name}`);
  return el;
}

// A small shop front. Its awning drops and its door opens under the pointer (see app.css).
export function shopFront() {
  const el = svg(92, ["wall", "M10 30h80v50H10z"], ["sees", "M50 40h30v22H50z"], ["wall", "M20 42h20v38H20z"], ["door-leaf", "M20 42h20v38H20z"],
    ["awning", "M12 10h76l8 20c0 6-4 9-8 9s-8-3-8-9c0 6-4 9-8 9s-8-3-8-9c0 6-4 9-8 9s-8-3-8-9c0 6-4 9-8 9s-8-3-8-9c0 6-4 9-8 9s-8-3-8-9c0 6-4 9-8 9s-8-3-8-9z"]);
  el.setAttribute("viewBox", "0 0 100 82");
  el.setAttribute("class", "shop-svg");
  return el;
}

// The mark: a bill with the highlighter drawn across the line that wasn't there before.
export function mark(size = 28) {
  const el = svg(size, ["mark-bill", "M4.500 1.500h15v21l-2.500-2-2.500 2-2.500-2-2.500 2-2.500-2-2.500 2z"], ["mark-rule", "M8 6.500h8"], ["mark-swipe", "M2 10.500h20v5H2z"]);
  el.setAttribute("class", "mark-svg");
  return el;
}
