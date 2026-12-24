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
| Verified in CI | 38 | SEC-01 to 05, SEC-07 to 14 (13); DET-01 to 03, 05 to 11, 13 to 15 (13); REL-01 to 12 (12) |
| Partly addressed | 3 | DET-04, DET-12, SEC-06 |

**Correction, 24 Dec:** an earlier version of this report said 39 of 41. It counted DET-04 and DET-12 as
verified while their rows said parts were open.
Verified findings can still have limits; each row states them.

## Findings

| ID | Finding (short) | Status | Evidence |
|---|---|---|---|
| SEC-01 | Guard misses redirect hops and WebSockets | Verified | `6d00292`; `worker/tests/test_a_guard_redirects.py` (10 tests: chains, loops, encoded and name targets, 307 POST replay, sub-resources, WebSocket); dev detector sweep re-run through the new guard (0 failures); CI `b5e5fe7` 7/7. The earlier gap (browser follows a redirect the probe did not see) is closed in `51602dc`: every response is paused and checked before the browser follows it, with real-browser tests, CI `bc30d5b` 7/7. Residual: cross-process frames and workers are covered by the first-hop probe and the egress proxy, not by this check |
| SEC-02 | Page text can make a report unservable | Verified | `cd52cc0`, CI `c2585bb` |
| SEC-03 | Browser container hardening / Chromium sandbox | Verified on Linux | Container limits `2fb5a5c`. Chromium sandbox `f22881e`: Playwright's published v1.64.1 seccomp profile plus two stated changes; the running processes are inspected, CI `f22881e` docker-stack. **Not tested on Docker Desktop for Mac** (see below) |
| SEC-04 | Worker mounts the whole repository | Verified | `2fb5a5c`: worker image carries only runtime assets, no bind mount, read-only root; topology tests plus in-container checks, CI `b5e5fe7` |
| SEC-05 | Caddyfile never validated; log filter | Verified | `67933f2`; the Caddyfile is validated and its log filter asserted in the Caddy image by `scripts/check_deploy_config.sh`, CI `bc30d5b` 7/7. The image digest pin stays a deployment gate |
| SEC-06 | Builds not reproducible | **Partly addressed** | *Python packages (done, `7911a54`, `94b1b0f`):* direct and indirect packages are pinned with PyPI's hashes in `docker/requirements/*.lock`; all four images and the CI jobs install with `--require-hashes`; one Playwright version (1.64.1) everywhere; the audit covers indirect packages. *Earlier:* weekly scan with SBOM. **Still open, for deployment time:** `apt-get upgrade` in the images can change OS packages between builds; the scanned image is not the one that would be deployed; Trivy and Caddy are pinned by tag |
| SEC-07 | Encoded paths bypass the deny list | Verified | `5373b7d`, CI `c2585bb` |
| SEC-08 | Browser control token / proxy not enforced by Playwright | Verified | `964026f`: the comments no longer claim a lock the browser server does not provide; the boundary is the network, checked by `scripts/stack_isolation.sh`, CI `bc30d5b` 7/7 |
| SEC-09 | Device `failure_reason` unscrubbed | Verified | `4e90634` |
| SEC-10 | Sign-in throttle shared-address lockout | Verified | `964026f`: a correct token is never throttled; `--no-proxy-headers`; `api/tests/test_p6_api.py`, CI `bc30d5b` 7/7 |
| SEC-11 | API container has an internet route | Verified | `a81c44a`: production overlay checked by `check_deploy_config.sh` and `tests/test_stack_topology.py`, CI `bc30d5b` 7/7. Checked as configuration only; nothing is deployed |
| SEC-12 | Isolation test lacks browser DNS check | Verified | `964026f`: DNS probe with a working control in `stack_isolation.sh`, CI `bc30d5b` 7/7 |
| SEC-13 | CI supply-chain hygiene gaps | Verified | `964026f`: no persisted checkout credentials, scan summary covers every image. `pip-audit` pinned to 2.10.1, the version PyPI served CI (`7625033`); it is not hash-locked, which belongs to SEC-06 |
| SEC-14 | PatternLab image defaults to `test` profile | Verified | `d6afacb`; G3 sets `test` explicitly, CI 7/7 |
| DET-01 | Expired evidence never deleted | Verified | `4e90634` (worker runs retention); CI `c2585bb` |
| DET-02 | Drip pricing false positives | Verified | `c2585bb`, validated on dev scenarios only; no held-out data used |
| DET-03 | Held-out data isolation | Verified | `63a6b2a` (loaders and ground truth, every split) and `7e90026` (stores are served only with the switch; both batches intact; `patternlab/tests/test_g2_heldout_access.py`; isolation scan covers all text files) |
| DET-04 | Eval scoring ignores what was found | **Partly addressed** | *Scoring (done, `fbb37b7`):* stage and target must match; per-scenario counts with 95% intervals. *Independent wording (`7625033`):* real shop texts labelled by university researchers, kept apart from our own tests and from the held-out batches (`eval/external/README.md`). Rules were committed (`51132b4`) before any text was read. **Still open:** independent cases exist for 2 of 7 patterns only (confirm shaming and countdown wording); English only |
| DET-05 | Basket sneaking false positives | Verified | `fbb37b7`. Variant names, free add-ons, unresolved names, quantity increases. The shopper's own changes (number field, dropdown, +/-, adding twice) are never flagged. Limit: once the shopper changes any quantity, the quantity check is off for that audit |
| DET-06 | Forced action asserts an untested cause | Verified | `fbb37b7`. Says what was seen, not why; low confidence alone; order updates are not marketing. The runner still does not tick the box to test the cause |
| DET-07 | Confirm-shaming lexicon | Verified | `fbb37b7`, widened in `7625033` (detector 2.2.0). Neutral declines are not flagged; curly apostrophes, which most real sites use, were not recognised before 2.2.0. Independent recall is in the section below |
| DET-08 | Static time read as a countdown | Verified | `fbb37b7`, widened in `7625033` (detector 2.2.0). Times of day, date stamps, time ranges, delivery slots and fixed durations are not countdowns; "reserved for 09:35 minutes" and "00 Days 02 Hrs 26 Mins" are. Minute-only countdowns are normally "not evaluated" |
| DET-09 | Wording guard blocks whole reports | Verified | `fbb37b7`. Applies to CheckoutLens's own text and reviewer notes; quoted page text is exempt (tested both ways). A word list cannot catch every legal conclusion |
| DET-10 | Evidence crops can show a different element | Verified | `fbb37b7`. A crop is attached only when exactly one element matches; struck and current prices are told apart |
| DET-11 | Unreadable pages give silent "no finding" | Verified | `fbb37b7`. No bill found, or a frame, canvas or open shadow root on the order summary: "not evaluated". Such content is detected, not read. Closed shadow roots cannot be detected |
| DET-12 | Textual evidence has no expiry | **Partly addressed** | *Expiry (done, `fbb37b7`):* step records and quoted evidence text are blanked 30 days after the audit. *Names and addresses (`7625033`):* removed from stored text, ARIA files and screenshots: whatever the run typed, labelled values, Indian address shapes, and names in an address block; prices, items and offers are tested to survive. **Still open:** (1) quotes inside findings, now redacted, stay until the audit is deleted (owner decision: expire them too, or keep the report readable); (2) a name standing alone, not typed by the run and not in an address block, is not recognised; (3) text stored before this change is not re-scanned |
| DET-13 | False-discount percentage parser | Verified | `fbb37b7`. Decimals read whole; "up to", "extra" and bank or coupon offers ignored |
| DET-14 | Stale documentation | Verified | `fbb37b7`. Backups, scanners, PatternLab profiles, evaluation results, evidence and held-out statements corrected in the README and docs |
| DET-15 | Unverified regulatory citation text | Verified | `056239d`: both official gazettes read page by page on egazette.gov.in and ccpa.doca.gov.in and fingerprinted (`docs/regulatory/README.md`). All rule and Annexure numbers confirmed. Three wordings corrected: the commencement date (1 Jan 2027) is stated, "in the 30 days before" is marked as our reading of rule 4(13), and a comparison the Guidelines do not make was removed. CI `94b1b0f` |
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
- **B** browser container: locked down (above). Chromium sandbox: verified on 24 Dec (`f22881e`).
- **C** worker mounts: whole-repository mount removed; image copies only required runtime assets.
- **D** roles: see `docs/database-roles.md`.
- **E** reproducible builds: Python packages hash-locked; OS packages and deployment by digest open (above).
- **F** held-out access control: see `docs/security-verification.md`.

No existing G3 protection was weakened: the egress proxy allow-list, request guard, deny lists,
payment simulation and evidence privacy are unchanged or stricter, no test was loosened to pass, and
no security exception was added to make CI pass. Held-out batches A (seven scenarios) and B (`holdb`)
are unchanged and were not used for detector tuning. Checked in git on 24 Dec: `HELDOUT.json` and
`HELDOUT_B.json` have one commit each (`6fbc4d3`, 3 Dec; `257f536`, 12 Dec); since then the scenario
definitions changed only by adding the access switch; the last held-out results are from 12 Dec; no CI
file sets the switch.

## CI evidence
- `c2585bb`: 7/7 jobs green (review-fix commits up to DET-02).
- `b5e5fe7`: 7/7 jobs green, including docker-g0, docker-g3 and docker-stack. This covers A, B, C and D.
- `d6afacb` (adds F, E-partial and SEC-14): 7/7 jobs green (python, dependency-audit, image-scan, secret-scan, docker-g0, docker-g3, docker-stack).
- `964026f`: failed at image build (a Dockerfile line of ours). Fixed in `bc30d5b`: **7/7 green**. The
  docker-stack log was checked for the PASS lines of the REL-06, REL-07 and REL-10 stack tests.
- `72d4b53` (first detector batch): **failed**. Four tests caught that a "ⓘ" icon was paired as a
  decline and that the DET-06 confidence had changed; `dependency-audit` failed on Pillow (below). The
  icon pairing was a regression and is fixed. The DET-06 expectation was updated on purpose, from
  medium to low.
- `fbb37b7` (DET-04 to DET-14): **6 of 7 green**: python (962 tests), image-scan, secret-scan, docker-g0,
  docker-g3, docker-stack. `dependency-audit` is red for Pillow only. "Verified" for these findings
  means every job that exercises them passed; the run as a whole is not green.
- `f22881e` (SEC-03): **6 of 7 green**; `dependency-audit` red for Pillow only, now after scanning every file.

- `701aa46` (docs only): **6 of 7 green**; `dependency-audit` red for Pillow only.
- `7625033` (detector 2.2.0, redaction r2), 24 Dec: **6 of 7 green**: python (1,084 tests, none skipped), image-scan,
  secret-scan, docker-g0, docker-g3, docker-stack. `dependency-audit` red; Pillow is its only advisory.
- `7911a54`: python failed at our own hygiene scan, which read digit runs in package hashes as phone numbers. It
  now skips exact pip hashes only.
- `94b1b0f` (hash-locked installs, citations), 24 Dec: **6 of 7 green**: python (1,088 tests), image-scan, secret-scan,
  docker-g0, docker-g3, docker-stack. `dependency-audit` red; Pillow is its only advisory, now with indirect packages
  included.

## Independent wording result (DET-04)
Found, of the texts the researchers labelled as the pattern. False alarms are over 1,171 other shop texts.

| Check | Half | Detector 2.1.0 (before) | Detector 2.2.0 (after) | 2.2.0 recall, 95% interval | False alarms |
|---|---|---|---|---|---|
| Confirm shaming | open (learned from) | 18 of 62 | 53 of 62 | 0.75-0.92 | 0 |
| Confirm shaming | **closed (never read)** | 29 of 67 | **50 of 67** | 0.63-0.84 | 0 |
| Countdown read | open (learned from) | 19 of 59 | 48 of 59 | 0.70-0.89 | 0 |
| Countdown read | **closed (never read)** | 18 of 70 | **51 of 70** | 0.61-0.82 | 0 |

Quote the closed rows. Our own scenarios show 100% for the same patterns, which shows how little that number
says. This is wording from 2018-2019 English-language shops, not accuracy on live websites. The closed half has
now been counted twice, so further rule changes make it weaker evidence each time.

## Chromium sandbox on Docker Desktop for Mac: not tested
The owner's Mac (Apple silicon) was reachable on 24 Dec only through a helper Linux VM that has no Docker, and
terminal windows cannot be typed into from this workspace. Nothing was run, so nothing is claimed. Two things
could differ there: Docker Desktop runs its own Linux kernel, and the browser image would be arm64, while CI
is amd64. To test, with Docker Desktop running, from an up-to-date copy of the repository:
`bash scripts/check_browser_sandbox.sh`. It ends in PASS or FAIL, uses no network or `.env`, and removes its
container. CI runs the same script on Linux.

## Open vulnerability: Pillow (CVE-2026-137940)
- **What:** integer overflow in the ImageMath divide and modulo operators; a crafted image can crash the
  process. Severity: medium.
- **Dependency path:** direct, `pillow==13.0.0` in `worker/requirements.txt` and
  `docker/requirements/api.in`, and from there in the api, worker and dev lock files. No package pulls it in
  indirectly.
- **Use:** `worker/checkoutlens_evidence` opens and crops our own screenshots. ImageMath is not used. That
  lowers exposure; it does not make the version safe.
- **Upstream, checked 24 Dec:** the fix is merged on the main branch (`13.1.0.dev0`). The newest release tag
  is 13.0.0.
- **Gate:** `dependency-audit` stays on and red. No exception, no suppression.
- **Resolved when:** 13.1.0 (or a later fixed version) is on PyPI, the two pins are changed, the lock
  workflow has produced new lock files, and the full CI passes on that commit.

## Remaining work, in order
1. Pillow 13.1.0, when released: change the pins, regenerate the locks (no owner step any more), full CI.
2. Owner: the result line of `bash scripts/check_browser_sandbox.sh` on the Mac.
3. Owner choice: whether quotes in old findings expire too. They are kept unless the owner says otherwise.
4. Independent cases for the other five patterns: they need pages, not sentences, made by another person.
5. At deployment time: images built once and deployed by digest, Trivy and Caddy by digest.
6. Unauthorised until separately approved: live deployment, third-party auditing, live-page case studies.
