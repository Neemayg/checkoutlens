# Scope and ethics

## What CheckoutLens is
A tool that walks a scripted checkout journey **up to the order summary**, records what a shopper sees at each step, and produces **technical observations and evidence** about possible dark-pattern signals for a human to review.

It also checks a bill that a signed-in person pastes in: it reads the lines, the person confirms them, and it shows what was added after the first price and whether the sums match. It never opens the shop the bill came from (approved by the owner on 24 Dec 2026, for use on the owner's own computer).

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
5. **Real data only from the person it belongs to, and as little as possible.**
   - Automated journeys type only values from `tests/fixtures/synthetic_data.json`, never real personal data.
   - A pasted bill is real data. The pasted text is never stored or logged. Only the lines the person confirmed, the total, the shop's name if they typed one and any problem note are kept, after names, phone numbers and addresses are removed (a name standing alone can be missed, DET-12). They are kept for 30 days or until the person deletes them, and are shown to nobody else, an admin included. The one exception is a problem note, which the admin reads.
   - Google sign-in stores a person's Google account number, name and email address, only for people the operator listed.
   - Real bills are never used as test data and never enter the repository or an AI service.
6. **No secrets, cookies, browser data, traces or personal data in the repository.** Enforced by `.gitignore`, `scripts/check_repo_hygiene.py` and gitleaks in CI.
7. False discount is a **price-integrity check** under Rule 4(13), separate from the 13 patterns in the 2023 Guidelines. The historical lowest price is never inferred from the MRP or a single visit.
8. Assisted mode (a human logs in, the tool observes) is **not built**. The Chrome button reads one page when a person presses it and must follow `docs/real-orders-rules.md`.

## Report disclaimer (fixed text)
> Technical observations and evidence only. Not legal advice. Not an audit certificate or a determination of regulatory compliance. Findings are signals requiring human review.
