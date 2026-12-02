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
- Gate G1 was first run in the cloud workspace and then repeated in GitHub CI (below).

## GitHub CI verification
| Field | Value |
|---|---|
| Run | `ci` #1, run ID **46945304691** (https://github.com/Neemayg/checkoutlens/actions/runs/46945304691) |
| Trigger | Manual (`workflow_dispatch`) by the repository owner, 2 Dec 2026 (UTC) |
| Commit | **`6a992e7`** on `main` = `62d7836` (Phase 1) + one line in `ci.yml` adding `workflow_dispatch`; no code or test changes |
| Overall | **Success**, total duration 2m 0s |

| Job | Result | Duration | Steps (all `success`) |
|---|---|---|---|
| `secret-scan` | ✅ | 8s | checkout · gitleaks over full history |
| `python` | ✅ | 1m 15s | checkout · setup-python · install deps · install Chromium · hygiene scan · ruff · mypy · pytest (includes T1.1–T1.5 and T0.1–T0.3, T0.5) |
| `docker-g0` | ✅ | 31s | checkout · `scripts/g0_docker_tests.sh` (T0.4 no runner egress, T0.6 migrations up/down/up) |

**Verification limits:**
- Results were read from the run page's job and step statuses. **The raw log output was not inspected**, because GitHub shows logs only to signed-in users and the reviewing browser was signed out. The steps exit non-zero on any failure (`set -euo pipefail`; pytest; the test script's explicit FAIL exits), so a `success` status means the checks passed, but the individual log lines (e.g. "51 passed", "PASS T0.4") were not seen in CI.
- Pushes made through the Claude GitHub App did not trigger workflow runs; this run was started manually.
- Three annotations, one per job: the pinned `actions/checkout`, `actions/setup-python` and `gitleaks/gitleaks-action` target Node.js 20, which GitHub is retiring, so it runs them on Node.js 24. Nothing failed; re-pinning is a separate maintenance change.

### Later runs (3 Dec 2026)
| Run | ID | Trigger | Commit | Result | Notes |
|---|---|---|---|---|---|
| #2 | 46947181421 | push | `62d7836` (Phase 1) | ❌ **Failure**, `secret-scan` only; `python` ✅, `docker-g0` ✅ | See analysis below |
| #3 | 46947471161 | push | `6a992e7` | ✅ Success (1m 28s) | Same code as run #1 |
| #4 | 46947545071 | manual | `78621f4` (Node 24 action pins) | ✅ Success (1m 56s), all 3 jobs | **No annotations**: the Node 20 deprecation warnings are gone |

**Run #2 `secret-scan` failure: analysis.** The only annotation was `ERROR: Unexpected exit code [1]` from gitleaks-action v2. In gitleaks-action, exit code 1 is a tool error, while detected leaks are reported as a separate leaks-found outcome. Run #2 was the first `push` event to the then-empty repository, so the action had no previous commit to scan from. Every scan of the same content passed: the full-history scans in runs #1 (`6a992e7`) and #4 (`78621f4`), and the push scan in run #3. Both full-history scans include `62d7836`. **Conclusion (inference, not log-verified):** a one-off tool error on the initial push, not a detected secret. The raw log and the SARIF artifact need a signed-in owner to view; checking them would turn this inference into a fact.

**What this does not establish:** CI covers the test store and the Phase 0 foundations only. The real egress proxy, SSRF protection and proxy-bypass tests are Phase 3 work. Third-party targets remain disabled, and nothing here means CheckoutLens is ready to audit external websites.
