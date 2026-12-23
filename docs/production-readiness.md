# Production-readiness assessment

Date: 18 Dec 2026. Commit assessed: `a187381` (CI green, all 6 jobs). Written from what actually
ran. "Not verified" means exactly that.

**Verdict: feature complete; production ready only for a single-operator, single-replica
deployment, and only after the deployment-time items below. Not live. Going live is the owner's decision.**

## Verified by running (CI)
| Area | Evidence |
|---|---|
| Detectors and evaluation | dev sweep 0 FP / 0 FN on 7 patterns; held-out A and B recorded. Same author wrote store and detectors, so this is not real-world accuracy |
| G3 egress and guards | docker-g0 / docker-g3 jobs; Smokescreen allow-list; payments simulated; held-out sets isolated |
| Full stack, real audit | docker-stack: audit through the remote browser reaches `committed`, report has evidence, 0 guard events |
| Browser isolation | browser cannot reach db, migrate, API, worker, or the internet; no secrets in its environment; control path required; nothing published |
| Crash recovery | browser killed mid-audit: restarts, worker untouched, interrupted audit ends in a terminal state, next audit succeeds |
| Auth and abuse | token required, throttling, trusted-proxy handling with spoofing tests |
| Backup | encrypted backup, restore into a new database with row-count, migration and artefact-hash checks; refuses live overwrite, wrong passphrase, damaged file |
| Dependencies | pip-audit over all pinned requirements: clean |
| Container images | Trivy scan of api, worker, browser, patternlab images: no fixable HIGH/CRITICAL (`b7ca824`) |
| Accessibility | automated structure, contrast, keyboard, focus checks |
| Demo seeding | `scripts/seed_demo.py` runs real audits against the live CI stack (run `f31724e`, all 6 jobs green) |
| Secrets in the repo | gitleaks and a repository hygiene scan |

## Not verified
- TLS, Caddy header handling and the real proxy chain (config is rendered and checked, never started).
- Any behaviour on a real website; third-party auditing is disabled and stays so.
- The Caddy image is not pinned by digest (deployment gate); Trivy and the base image are pinned by tag/digest but security updates are applied at build time.
- Screen-reader use; backups on production-sized data; scheduled or off-site backups.
- More than one API replica (throttle is per process), more than one operator (single shared token).
- Metrics scraping and alerting (endpoint and suggested rules exist; nothing wired).
- The demo video; the official Gazette text and the CCPA orders themselves.

## Before going live (owner actions and approval)
1. Approve a hosting target and a domain; supply real secrets through the secret store, not `.env` in git.
2. Pin the Caddy image digest.
3. Start the deployment overlay once on a staging host and run `scripts/check_deploy_config.sh` plus a real audit through the edge.
4. Schedule `scripts/backup.sh`, copy backups off the host, do one restore drill.
5. Wire `/metrics` to a scraper and set the alerts in `docs/observability.md`.
6. Decide on per-user accounts if more than one person will operate it.

## Standing limits
CheckoutLens reports observed patterns that need review. It does not claim a company broke the law
and is not legal advice or a regulator certification.


## Update 20 Dec 2026: after the AI-assisted independent review

Full detail: `docs/independent-review.md` (three AI agents, not human or third-party auditors; not a
completed security audit). Verified in CI at `b5e5fe7` (7/7 jobs, including the integrated stack):

| Area | State |
|---|---|
| Request guard follows redirects hop by hop, WebSockets neutralised (A) | Verified |
| Browser container: read-only root, no capabilities, no-new-privileges, resource limits (B) | Verified |
| **Chromium sandbox** | **Not enabled, unresolved** (needs Playwright's seccomp profile); `docs/browser-sandbox.md` |
| Worker has no repository mount; image carries only runtime assets (C) | Verified |
| Separate migrator / API / worker / backup database roles; backup and restore under those roles (D) | Verified |
| Held-out stores served only with the explicit switch (F) | Verified, CI `d6afacb` 7/7 |
| Hash-locked, reproducible builds (E) | **Not done**: tooling added, no locks generated; owner step in `docs/reproducible-builds.md` |
| Open review findings | 22 of 41 (listed in the report) |

The verdict above is unchanged: not live, single operator, and not hash-locked.

## Update 24 Dec 2026: release candidate RC1 is not complete

CI at `f22881e`: 6 of 7 jobs green. This section replaces the rows above where they differ.

| RC1 condition | State |
|---|---|
| Review findings resolved | 39 of 41 verified in CI. Left: SEC-06 (below) and DET-15 (needs the Gazette PDF) |
| Chromium sandbox on | Done, checked on the running processes |
| Reproducible dependencies verified | **Not done.** Owner step in `docs/reproducible-builds.md` |
| Full CI green | **No.** `dependency-audit` fails on Pillow 13.0.0 (CVE-2026-137940). No exception was added |

Detector 2.1.0 on the dev scenarios: 0 misses, 0 false alarms, 0 wrong targets. The positive sets are
small (2 to 21 scenarios per pattern), so the intervals are wide: `eval/results/2026-12-23-dev.md`. The
held-out batches have not been run with 2.1.0.
