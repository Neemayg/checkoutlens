# AI-assisted independent code review: consolidated report

**What this is.** An AI-assisted independent code review. Three AI agents (security, detection
quality, reliability) reviewed the repository without the build context and wrote 41 findings. It is
**not** a completed third-party security audit and not a review by independent human auditors. No
third-party auditing, live deployment or live-page case study has taken place or is authorised.

**Status words used below.**
- *Implemented*: the code or configuration change is committed.
- *Tested*: a regression test for it exists and passed (locally or in CI, stated).
- *Verified*: it passed in the CI run named, including the integrated Docker Compose stack where
  the change touches containers, roles or backups.
- *Unresolved*: not done, or only partly done. The gap is stated.

Reviewer reports: `/home/claude/review/{sec,det,rel}.md` in the development workspace (not committed).

## Summary of outcome

| State (41 findings: 3 High, 38 Medium or Low, 0 Critical) | Count | Which |
|---|---|---|
| Verified in CI | 38 | SEC-01, 02, 04, 05, 07 to 14; DET-01 to 14; REL-01 to 12 |
| Partly done | 2 | SEC-03 (Chromium sandbox), SEC-06 (hash locks) |
| Open, blocked | 1 | DET-15 (Gazette PDF) |

None was dropped. DET-04 and DET-12 have parts that remain unresolved, stated in their rows.

## Findings

| ID | Finding (short) | Status | Evidence |
|---|---|---|---|
| SEC-01 | Guard misses redirect hops and WebSockets | Verified | `6d00292`; `worker/tests/test_a_guard_redirects.py` (10 tests: chains, loops, encoded and name targets, 307 POST replay, sub-resources, WebSocket); dev detector sweep re-run through the new guard (0 failures); CI `b5e5fe7` 7/7. The earlier gap (browser follows a redirect the probe did not see) is closed in `51602dc`: every response is paused and checked before the browser follows it, with real-browser tests, CI `bc30d5b` 7/7. Residual: cross-process frames and workers are covered by the first-hop probe and the egress proxy, not by this check |
| SEC-02 | Page text can make a report unservable | Verified | `cd52cc0`, CI `c2585bb` |
| SEC-03 | Browser container hardening / Chromium sandbox | **Partly done** | Read-only root, `cap_drop ALL`, `no-new-privileges`, pid/memory/cpu limits: implemented in `2fb5a5c`, checked by `scripts/stack_isolation.sh` in CI `b5e5fe7`. **The Chromium sandbox is still off** (Playwright launches `--no-sandbox`); enabling it needs Playwright's seccomp profile, which could not be obtained here. See `docs/browser-sandbox.md` |
| SEC-04 | Worker mounts the whole repository | Verified | `2fb5a5c`: worker image carries only runtime assets, no bind mount, read-only root; topology tests plus in-container checks, CI `b5e5fe7` |
| SEC-05 | Caddyfile never validated; log filter | Verified | `67933f2`; the Caddyfile is validated and its log filter asserted in the Caddy image by `scripts/check_deploy_config.sh`, CI `bc30d5b` 7/7. The image digest pin stays a deployment gate |
| SEC-06 | Builds not reproducible | **Partly done** | Weekly scan with SBOM, lock script (`5d401fd`). Dependabot removed by owner decision (`3e089c2`). **No hash-locked requirements** (owner step; no unverified hash was committed). `pip-audit` itself is unpinned. `docs/reproducible-builds.md` |
| SEC-07 | Encoded paths bypass the deny list | Verified | `5373b7d`, CI `c2585bb` |
| SEC-08 | Browser control token / proxy not enforced by Playwright | Verified | `964026f`: the comments no longer claim a lock the browser server does not provide; the boundary is the network, checked by `scripts/stack_isolation.sh`, CI `bc30d5b` 7/7 |
| SEC-09 | Device `failure_reason` unscrubbed | Verified | `4e90634` |
| SEC-10 | Sign-in throttle shared-address lockout | Verified | `964026f`: a correct token is never throttled; `--no-proxy-headers`; `api/tests/test_p6_api.py`, CI `bc30d5b` 7/7 |
| SEC-11 | API container has an internet route | Verified | `a81c44a`: production overlay checked by `check_deploy_config.sh` and `tests/test_stack_topology.py`, CI `bc30d5b` 7/7. Checked as configuration only; nothing is deployed |
| SEC-12 | Isolation test lacks browser DNS check | Verified | `964026f`: DNS probe with a working control in `stack_isolation.sh`, CI `bc30d5b` 7/7 |
| SEC-13 | CI supply-chain hygiene gaps | Verified, one gap | `964026f`: no persisted checkout credentials, scan summary covers every image, CI `bc30d5b` 7/7. Unpinned `pip-audit` is tracked under SEC-06 |
| SEC-14 | PatternLab image defaults to `test` profile | Verified | `d6afacb`; G3 sets `test` explicitly, CI 7/7 |
| DET-01 | Expired evidence never deleted | Verified | `4e90634` (worker runs retention); CI `c2585bb` |
| DET-02 | Drip pricing false positives | Verified | `c2585bb`, validated on dev scenarios only; no held-out data used |
| DET-03 | Held-out data isolation | Verified | `63a6b2a` (loaders and ground truth, every split) and `7e90026` (stores are served only with the switch; both batches intact; `patternlab/tests/test_g2_heldout_access.py`; isolation scan covers all text files) |
| DET-04 | Eval scoring ignores what was found | Verified | `fbb37b7`. Stage and target must match the manifest; per-scenario counts with 95% intervals in results and dashboard. Dev re-scored (`eval/results/2026-12-23-dev.md`). **Unresolved part:** positives worded by someone other than the author |
| DET-05 | Basket sneaking false positives | Verified | `fbb37b7`. Variant names, free add-ons, unresolved names, quantity increases. The shopper's own changes (number field, dropdown, +/-, adding twice) are never flagged. Limit: once the shopper changes any quantity, the quantity check is off for that audit |
| DET-06 | Forced action asserts an untested cause | Verified | `fbb37b7`. Says what was seen, not why; low confidence alone; order updates are not marketing. The runner still does not tick the box to test the cause |
| DET-07 | Confirm-shaming lexicon | Verified | `fbb37b7`. Neutral first-person declines are not flagged; a decline without a "no" word is paired only if it is in the first person |
| DET-08 | Static time read as a countdown | Verified | `fbb37b7`. Times of day, delivery estimates and fixed durations are not countdowns, checked in a real browser. `72d4b53` parsed "2h 15m" but the page script never passed such text on; corrected in the follow-up commit. Minute-only countdowns are normally "not evaluated" |
| DET-09 | Wording guard blocks whole reports | Verified | `fbb37b7`. Applies to CheckoutLens's own text and reviewer notes; quoted page text is exempt (tested both ways). A word list cannot catch every legal conclusion |
| DET-10 | Evidence crops can show a different element | Verified | `fbb37b7`. A crop is attached only when exactly one element matches; struck and current prices are told apart |
| DET-11 | Unreadable pages give silent "no finding" | Verified | `fbb37b7`. No bill found, or a frame, canvas or open shadow root on the order summary: "not evaluated". Such content is detected, not read. Closed shadow roots cannot be detected |
| DET-12 | Textual evidence has no expiry | Verified | `fbb37b7`. Migration 0010: step records and quoted evidence text are blanked 30 days after the audit; wider redaction (UPI, card, PAN, split phone numbers). **Unresolved part:** quotes inside findings stay until the audit is deleted; names, street addresses and PIN codes are not redacted; the address block is not masked in screenshots |
| DET-13 | False-discount percentage parser | Verified | `fbb37b7`. Decimals read whole; "up to", "extra" and bank or coupon offers ignored |
| DET-14 | Stale documentation | Verified | `fbb37b7`. Backups, scanners, PatternLab profiles, evaluation results, evidence and held-out statements corrected in the README and docs |
| DET-15 | Unverified regulatory citation text | Open, blocked | Needs the official Gazette PDF from the owner |
| REL-01 | Retention, orphan cleanup, audit deletion never run | Verified | `4e90634` |
| REL-02 | Backup retention can delete good backups | Verified | `9211440` |
| REL-03 | One-leased-job-per-target claim error kills worker | Verified | `ed3fc25`, new CI DB test |
| REL-04 | Migration runner not atomic | Verified | `6523bb3`; later rewritten as the role-aware runner in `1941800` and run against real PostgreSQL |
| REL-05 | One superuser shared by everything | Verified | `1941800` (migrator, api, worker, backup roles); `tests/test_db_roles.py` (privilege matrix, denied operations, worker SQL as `cl_worker`, down/up migrations, pre-existing databases, weak passwords); backup and restore as the new roles with post-restore privilege checks in `scripts/stack_backup_test.sh`; CI `b5e5fe7` incl. docker-stack |
| REL-06 | Backups not a consistent snapshot | Verified | `6c6d85e`: a backup taken during a running audit restores cleanly; lost evidence is reported and refused, CI `bc30d5b` 7/7 (docker-stack) |
| REL-07 | No graceful shutdown or DB reconnect | Verified | `d7c8388`, `a81c44a`: a database restart mid-audit and a graceful stop mid-audit both keep attempt 1; killed connections, poison results and retry delay in `worker/tests/test_t3_worker.py`, CI `bc30d5b` 7/7 |
| REL-08 | Crash tests do not prove recovery | Verified | `6523bb3` |
| REL-09 | API DB pool, timeouts, `/healthz` | Verified | `964026f`: connection and statement timeouts, `/healthz` without I/O, `/metrics` survives a database outage, CI `bc30d5b` 7/7. No connection pool (the package version could not be verified here) |
| REL-10 | Restore step untested for app readability | Verified | `6c6d85e`: restored evidence is readable and writable by the app user, CI `bc30d5b` 7/7 (docker-stack) |
| REL-11 | Idempotency-key and queue-cap edge cases | Verified | `964026f`, migration 0009: a key reused with a different body is refused; the queue cap is serialised, CI `bc30d5b` 7/7 |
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
- `964026f`: failed at image build (a Dockerfile line of ours). Fixed in `bc30d5b`: **7/7 green**. The
  docker-stack log was read line by line for the REL-06, 07, 10 and SEC-12 checks named above.
- `72d4b53` (first detector batch): **failed**. Four tests caught that a "ⓘ" icon was paired as a
  decline and that the DET-06 confidence had changed; `dependency-audit` failed on Pillow (below). The
  icon pairing was a regression and is fixed. The DET-06 expectation was updated on purpose, from
  medium to low.
- `fbb37b7` (DET-04 to DET-14): **6 of 7 green**: python (962 tests), image-scan, secret-scan, docker-g0,
  docker-g3, docker-stack. `dependency-audit` is red for Pillow only. "Verified" for these findings
  means every job that exercises them passed; the run as a whole is not green.
- The Chromium sandbox probe in CI `bc30d5b` reports that Chromium's sandbox does **not** start under
  Docker's default seccomp profile. The browser is not fully hardened.

## Open vulnerability: Pillow (CVE-2026-137940)
`pip-audit` fails on `pillow==13.0.0`: an integer overflow in the ImageMath divide and modulo
operators that can crash the process (medium severity). The fix is announced for 13.1.0, which was not
on PyPI on 23 December 2026. CheckoutLens does not use ImageMath, so the affected code is not reached
from our code. No exception was added: `dependency-audit` stays red until the fixed version is released and
pinned, or the owner decides otherwise.

## Remaining work, in order
1. Owner: run `scripts/lock_requirements.sh` on a machine with PyPI access, review and commit the locks.
2. Obtain Playwright's seccomp profile, enable the Chromium sandbox, re-run the isolation checks.
3. Pin Pillow 13.1.0 when it is released, which should turn `dependency-audit` green.
4. Owner-only and unauthorised until separately approved: live deployment, third-party auditing,
   live-page case studies, Caddy digest pin, screen-reader pass, the Gazette PDF.
