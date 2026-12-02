# Scope and ethics

## What CheckoutLens is
A tool that walks a scripted checkout journey **up to the order summary**, records what a shopper sees at each step, and produces **technical observations and evidence** about possible dark-pattern signals for a human to review.

## What it is not
- It does **not** perform the yearly dark-pattern self-audit required of e-commerce entities by Rule 4(15) of the Consumer Protection (E-Commerce) (Amendment) Rules, 2026 (G.S.R. 789(E)). That audit is the entity's own responsibility.
- It does **not** issue, imitate or substitute for the certificate under that rule.
- It is **not** legal advice and does **not** establish regulatory compliance.
- It never states that a company broke the law. Output uses "observed — needs review", and accusatory words are blocked by a test (`worker/checkoutlens_core/constants.py`).

## Hard rules
1. **Never** bypass logins, OTPs, CAPTCHAs, paywalls, bot protection or any other access control. Stop and record "not evaluated".
2. **Never** submit an order or a payment. Journeys end at the order summary; PatternLab's payment page is simulated.
3. **No "audit any URL" feature.** Targets are allowlisted. Third-party targets are **disabled** (enforced by a database constraint) until the full G3 security gate passes.
4. Third-party pages are used only when robots.txt **and** the terms of use permit automated access, at a low rate, logged out. If in doubt, skip the site.
5. **No real personal data.** Journeys type only values from `tests/fixtures/synthetic_data.json`.
6. **No secrets, cookies, browser data, traces or personal data in the repository.** Enforced by `.gitignore`, `scripts/check_repo_hygiene.py` and gitleaks in CI.
7. False discount is a **price-integrity check** under Rule 4(13), separate from the 13 patterns in the 2023 Guidelines. The historical lowest price is never inferred from the MRP or a single visit.
8. Assisted mode (a human logs in, the tool observes) is **deferred** and needs a separate privacy review.

## Report disclaimer (fixed text)
> Technical observations and evidence only. Not legal advice. Not an audit certificate or a determination of regulatory compliance. Findings are signals requiring human review.
