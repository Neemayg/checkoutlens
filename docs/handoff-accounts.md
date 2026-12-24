# Handoff: accounts, pasted bills and the new interface (24 Dec 2026)

Branch `accounts-and-bills`, started from `main` at `cd1d45c`. **Not merged and not finished.** Delete this file when it is.

## Approved by the owner on 24 Dec 2026
Designs, Google-only sign-in, checking pasted real bills, on the owner's own computer. **No public launch, no live-site case
studies, no third-party auditing.** Payments stay simulated. `docs/scope-and-ethics.md` still applies. RC1's three known limits
(DET-04, DET-12, SEC-06) have not been accepted by name; ask.

## Built
| Part | Where |
|---|---|
| Users, sessions, bills; an owner on every check | `db/migrations/0012_accounts_bills.*`, `db/roles/grants.sql` |
| Google sign-in (code flow, PKCE, state, nonce), sessions, invited addresses only | `api/checkoutlens_api/accounts.py` |
| Sign-in, bill, accuracy try-out and admin routes | `api/checkoutlens_api/people.py` |
| Ownership checks on the older routes | `api/checkoutlens_api/app.py` (`auth`, `visible`) |
| Reading and checking a pasted bill | `api/checkoutlens_api/bills.py` |
| Expiry of bills and sessions after 30 and 7 days | `worker/checkoutlens_worker/retention.py` |
| Landing page with a 6.4 s film, all pages, light and dark | `api/checkoutlens_api/static/` (`landing.js`, `pages.js`, `lib.js`, `record.js`, `app.css`) |

Tested in a cloud workspace: `api/tests`, `ruff`, `mypy`, the hygiene scan. A real browser went from the film to a checked bill,
and the "two shops" test on the accuracy page ran two real demo-shop audits. **Not tested:** real Google sign-in (tests use a
stand-in), Docker with this branch, the full test suite and the full CI run.

Until Google is configured, `CL_ADMIN_TOKEN` (the setup key) signs in one local owner account. After that it only works for scripts.

## Left to do
1. **Wire up Google.** Pass `CL_GOOGLE_CLIENT_ID`, `CL_GOOGLE_CLIENT_SECRET`, `CL_ADMIN_EMAILS`, `CL_ALLOWED_EMAILS` and
   `CL_PUBLIC_URL` to the `api` service in `docker-compose.stack.yml` (all optional). Add them to `.env.example` and
   `docs/environment.md`.
2. **Add `bash scripts/demo.sh google`.** It asks for the client ID, secret and admin address and writes them to `.env`. The
   sign-in page already tells people to run it. The owner types these himself; never put them in Git or a chat.
3. **Write `docs/google-sign-in.md`,** which the sign-in page also mentions. Redirect address:
   `http://127.0.0.1:8080/auth/google/callback`.
4. **Update the docs:** README and its picture, `docs/scope-and-ethics.md` (pasted bills now hold real data, so rule 5 needs
   rewording), `docs/security-verification.md` (accounts, sessions, sign-out), `docs/database-roles.md`,
   `docs/accessibility.md` ("Setup key"), `docs/real-orders-rules.md` (approved, form first), last line of `scripts/demo.sh`.
5. **Extend `scripts/stack_smoke.sh`** with a key sign-in and one saved bill, so the real database roles are exercised.
6. **Run everything:** full `pytest`, then all 7 CI jobs. Do not carry over a green result from an earlier commit.
7. **Later:** the Chrome button, under `docs/real-orders-rules.md`.

## Known issues
- In the deployment files the API has no internet route on purpose (SEC-11), so Google sign-in cannot work there yet. It needs
  a narrow route to `oauth2.googleapis.com`. Do not simply open the network.
- The seven bill layouts in `api/tests/test_bills.py` imitate shops; none came from a real one. Accuracy on real bills is unmeasured.
- `tests/test_db_roles.py` has one test that fails where Postgres lacks the `plpython3u` files. It passes in CI.

## Rules that must hold
Never run or tune against the held-out batches. Never invent hashes, results or accuracy numbers. Never weaken a security check to
pass a test. Never commit secrets or real bills. Findings never use the words in `BANNED_TERMS`.
