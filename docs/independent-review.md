# AI-assisted independent code review: consolidated report

**What this is.** An AI-assisted independent code review. Three AI agents (security, detection
quality, reliability) reviewed the repository without the build context and wrote 41 findings. It is
**not** a completed third-party security audit and not a review by independent human auditors. No
third-party auditing, live deployment or live-page case study has taken place or is authorised.

**Status words used below.**
- *Implemented*: the code or configuration change is committed.
- *Tested*: a regression test for it exists and passed (locally or in CI, stated).
- *Verified*: it passed in the full CI run named, including the integrated Docker Compose stack where
  the change touches containers, roles or backups.
- *Unresolved*: not done, or only partly done. The gap is stated.

Reviewer reports: `/home/claude/review/{sec,det,rel}.md` in the development workspace (not committed).

## Summary of outcome

| Severity (reviewers' rating) | Count | Fixed and verified | Partly done | Open |
|---|---|---|---|---|
| Critical | 0 | - | - | - |
| High | 3 | 3 | 0 | 0 |
| Medium and Low | 38 | 13 | 3 | 22 |

Of the 41 findings: **16 are fixed and verified in CI** (SEC-01, 02, 04, 07, 09, 14; DET-01, 02, 03;
REL-01, 02, 03, 04, 05, 08, 12), **3 are partly
done** (SEC-03, SEC-06, REL-10) and **22 are open**. The open ones are listed; none was dropped.

## Findings

| ID | Finding (short) | Status | Evidence |
|---|---|---|---|
| SEC-01 | Guard misses redirect hops and WebSockets | Verified | `6d00292`; `worker/tests/test_a_guard_redirects.py` (10 tests: chains, loops, encoded and name targets, 307 POST replay, sub-resources, WebSocket); dev detector sweep re-run through the new guard (0 failures); CI `b5e5fe7` 7/7. Residual: the browser still follows the first response itself, so a hostile server could answer a repeat probe differently; every hop is also still limited by the egress proxy |
| SEC-02 | Page text can make a report unservable | Verified | `cd52cc0`, CI `c2585bb` |
| SEC-03 | Browser container hardening / Chromium sandbox | **Partly done** | Read-only root, `cap_drop ALL`, `no-new-privileges`, pid/memory/cpu limits: implemented in `2fb5a5c`, checked by `scripts/stack_isolation.sh` in CI `b5e5fe7`. **The Chromium sandbox is still off** (Playwright launches `--no-sandbox`); enabling it needs Playwright's seccomp profile, which could not be obtained here. See `docs/browser-sandbox.md` |
| SEC-04 | Worker mounts the whole repository | Verified | `2fb5a5c`: worker image carries only runtime assets, no bind mount, read-only root; topology tests plus in-container checks, CI `b5e5fe7` |
| SEC-05 | Caddyfile never validated; log filter | Open | |
| SEC-06 | Builds not reproducible | **Partly done** | Dependabot, weekly scan with SBOM, lock script (`5d401fd`). **No hash-locked requirements**: PyPI is unreachable from the workspace and no unverified hash was committed. `docs/reproducible-builds.md` |
| SEC-07 | Encoded paths bypass the deny list | Verified | `5373b7d`, CI `c2585bb` |
| SEC-08 | Browser control token / proxy not enforced by Playwright | Open | |
| SEC-09 | Device `failure_reason` unscrubbed | Verified | `4e90634` |
| SEC-10 | Sign-in throttle shared-address lockout | Open | |
| SEC-11 | API container has an internet route | Open | |
| SEC-12 | Isolation test lacks browser DNS check | Open | |
| SEC-13 | CI supply-chain hygiene gaps | Open (partly eased by Dependabot) | |
| SEC-14 | PatternLab image defaults to `test` profile | Verified | `d6afacb`; G3 sets `test` explicitly, CI 7/7 |
| DET-01 | Expired evidence never deleted | Verified | `4e90634` (worker runs retention); CI `c2585bb` |
| DET-02 | Drip pricing false positives | Verified | `c2585bb`, validated on dev scenarios only; no held-out data used |
| DET-03 | Held-out data isolation | Verified | `63a6b2a` (loaders and ground truth, every split) and `7e90026` (stores are served only with the switch; both batches intact; `patternlab/tests/test_g2_heldout_access.py`; isolation scan covers all text files) |
| DET-04 | Eval scoring ignores what was found | Open | |
| DET-05 | Basket sneaking false positives | Open | |
| DET-06 | Forced action asserts an untested cause | Open | |
| DET-07 | Confirm-shaming lexicon | Open | |
| DET-08 | Static time read as a countdown | Open | |
| DET-09 | Wording guard blocks whole reports | Open (SEC-02 narrowed it to our own text) | |
| DET-10 | Evidence crops can show a different element | Open | |
| DET-11 | Unreadable pages give silent "no finding" | Open | |
| DET-12 | Textual evidence has no expiry | Open | |
| DET-13 | False-discount percentage parser | Open | |
| DET-14 | Stale documentation | Open (this report and the docs listed below correct several statements) | |
| DET-15 | Unverified regulatory citation text | Open (the official Gazette PDF is still owner-pending) | |
| REL-01 | Retention, orphan cleanup, audit deletion never run | Verified | `4e90634` |
| REL-02 | Backup retention can delete good backups | Verified | `9211440` |
| REL-03 | One-leased-job-per-target claim error kills worker | Verified | `ed3fc25`, new CI DB test |
| REL-04 | Migration runner not atomic | Verified | `6523bb3`; later rewritten as the role-aware runner in `1941800` and run against real PostgreSQL |
| REL-05 | One superuser shared by everything | Verified | `1941800` (migrator, api, worker, backup roles); `tests/test_db_roles.py` (privilege matrix, denied operations, worker SQL as `cl_worker`, down/up migrations, pre-existing databases, weak passwords); backup and restore as the new roles with post-restore privilege checks in `scripts/stack_backup_test.sh`; CI `b5e5fe7` incl. docker-stack |
| REL-06 | Backups not a consistent snapshot | Open | |
| REL-07 | No graceful shutdown or DB reconnect | Open | |
| REL-08 | Crash tests do not prove recovery | Verified | `6523bb3` |
| REL-09 | API DB pool, timeouts, `/healthz` | Open (role-level `statement_timeout` now bounds queries) | |
| REL-10 | Restore step untested for app readability | Partly covered: the restored database is now checked for ownership and per-role access; restored artefact file readability by the app is still not tested | |
| REL-11 | Idempotency-key and queue-cap edge cases | Open | |
| REL-12 | Missing indexes | Verified | migration `0007`, applied in every CI database test |


## What was changed for the six approved architectural items

- **A** request guard: hop-by-hop redirect probing, method rules, redirect loop limit, WebSocket
  neutralisation (`websocket_blocked` event, migration 0007). Does not change the egress proxy.
- **B** browser container: locked down (above). Chromium sandbox **unresolved**.
- **C** worker mounts: whole-repository mount removed; image copies only required runtime assets.
- **D** roles: see `docs/database-roles.md`.
- **E** reproducible builds: partial (above).
- **F** held-out access control: see `docs/security-verification.md`.

No existing G3 protection was weakened: the egress proxy allow-list, request guard, deny lists,
payment simulation and evidence privacy are unchanged or stricter, no test was loosened to pass, and
no security exception was added to make CI pass. Held-out batches A (seven scenarios) and B (`holdb`)
are unchanged and were not used for detector tuning.

## CI evidence
- `c2585bb`: 7/7 jobs green (review-fix commits up to DET-02).
- `b5e5fe7`: 7/7 jobs green, including docker-g0, docker-g3 and docker-stack. This covers A, B, C and D.
- `d6afacb` (adds F, E-partial and SEC-14): 7/7 jobs green (python, dependency-audit, image-scan, secret-scan, docker-g0, docker-g3, docker-stack). This is the final state for this report.
- The Chromium sandbox probe in the stack isolation script prints an informational line only; its
  outcome was not read from the CI log here, so the sandbox is treated as not enabled.

## Side effect to be aware of
Adding `.github/dependabot.yml` caused Dependabot to open update pull requests against the public
repository. They only propose changes and nothing merges them. Unreviewed dependency updates must not
be merged without tests and review; close them or remove the Dependabot file if unwanted.

## Remaining work, in order
1. Owner: run `scripts/lock_requirements.sh` on a machine with PyPI access, review and commit the locks.
2. Obtain Playwright's seccomp profile, enable the Chromium sandbox, re-run the isolation checks.
3. Open Medium findings: SEC-05, SEC-08, SEC-10 to 13; REL-06, 07, 09, 11; DET-04 to 08, 10 to 13.
4. Owner-only and unauthorised until separately approved: live deployment, third-party auditing,
   live-page case studies, Caddy digest pin, screen-reader pass, the Gazette PDF.
