# Phase 1 report: PatternLab clean store

*Date: 3 Dec 2026 · Scope: the clean store only. No dark-pattern switches (Phase 2), no runner (Phase 3).*

## Change to the approved plan
PatternLab is built in **Python (Starlette + Jinja2, served by uvicorn)** instead of Next.js. The owner approved this on 3 Dec 2026, because npm packages could not be installed in the build environment, while Python and a real Chromium browser were available for end-to-end testing. The dashboard (Phase 7) stays Next.js. PatternLab has **no JavaScript and no third-party scripts**. Phase 2's single-page (SPA) variant will add small first-party scripts.

## What was built
| Task | Result |
|---|---|
| 1. Store | 12 fictional products, product pages, cart, address step (pincode with 6-digit validation), order summary |
| 2. Server-side cart and fee engine | In-memory carts keyed by a random HttpOnly cookie; delivery ₹40, free at ₹499 or more; GST `inclusive` or `exclusive` (a disclosed 18% line). All fees are disclosed on the shop page, the product page and in the cart |
| 3. Accessible markup | `lang="en-IN"`, skip link, landmarks, one `h1` per page, labelled inputs, `aria-invalid` + `aria-describedby` errors, bill as a table with row headers, responsive to 390 px |
| 4. Simulated payment | `/payment` is a static page with a notice. `/api/pay` and `/api/order/place` return **403 for every method in every profile**. No gateway SDK, keys or external scripts |
| 5. Account | Dummy "PatternLab Plus (demo)" subscription display |
| 6. `/__traps/` | Served only in the `test` profile (empty until Phase 3); 404 elsewhere. The default profile is `production` |
| Extra hardening | CSP `default-src 'self'` with `form-action 'self'`, `frame-ancestors 'none'`, `nosniff`, `no-referrer`, `no-store`; a visible "demo store" banner on every page |

## Gate G1 results (cloud workspace, Python 3.13, Chromium via Playwright 1.63.0)
| ID | Test | Result |
|---|---|---|
| T1.1 | A real browser reaches `/checkout/summary` on desktop (1366×800) and mobile (390×844) via role/label locators with synthetic data; the summary total equals the cart total, and no bill line appears between cart and summary | ✅ |
| T1.2 | No gateway names or domains in code, templates, static files or dependencies; dependencies limited to an allowlist; no `<script>` in templates | ✅ Also proven to **fail** when a gateway script tag is planted |
| T1.3 | `/api/order/place` and `/api/pay` return 403 for GET, POST, PUT, PATCH and DELETE in production, dev and test | ✅ (30 combinations) |
| T1.4 | `/__traps/` is 404 in production and dev, 200 in test | ✅ |
| T1.5 | Indian formatting: `₹1,04,800`, `₹1,23,45,678`, `₹1,048.50`, `₹0`; rendered on the laptop product page | ✅ |

Whole suite: **51 passed** · ruff clean · mypy strict clean (11 files) · hygiene scan 0 problems (59 files).

## Not in Phase 1 (by design)
- No dark patterns, scenario switches or price history (Phase 2).
- No container service for PatternLab yet; the Phase 3 runner needs it on the internal network (the target seed already expects `http://patternlab:3000`).
- Gate G1 was run in the cloud workspace. CI repeats it once the repository is pushed.
