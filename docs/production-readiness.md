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
- The demo video; the CCPA orders themselves. (The official Gazette texts were checked on 24 Dec 2026.)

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

This section replaces the rows above where they differ. Evidence: `docs/independent-review.md`.
- `7911a54`: python failed at our own hygiene scan, which read digit runs in package hashes as phone numbers. It
  now skips exact pip hashes only.
- `94b1b0f` (hash-locked installs, citations), 24 Dec: **6 of 7 green**: python (1,088 tests), image-scan, secret-scan,
  docker-g0, docker-g3, docker-stack. `dependency-audit` red; Pillow is its only advisory, now with indirect packages
  included.

| RC1 condition | State |
|---|---|
| Review findings resolved | **38 of 41 verified.** Partly addressed: DET-04, DET-12, SEC-06. RC1 needs the owner to accept these as known limits, or to have them finished |
| Chromium sandbox on | Done on Linux, checked on the running processes. Also passed on the owner's Apple silicon Mac |
| Reproducible dependencies verified | **Done for Python packages**: exact versions with hashes, enforced in every image and CI job. OS packages can still change between builds |
| Full CI green | Pillow, the one failing dependency, was removed in `c653aed`; `dependency-audit` passes on that commit. See the Actions page for the current commit |

**Detection quality, detector 2.2.0.** Our own development scenarios: 0 misses, 0 false alarms. Independent shop
wording that nobody here had read: 50 of 67 shaming texts (0.63-0.84) and 51 of 70 countdowns (0.61-0.82),
no false alarms in 1,171 other texts. Five patterns have no independent test. The held-out batches have not
been run with 2.1.0 or 2.2.0. Accuracy on live websites is unknown.

**Stored personal data.** Names and addresses are removed from stored text and blacked out in screenshots, with
the limits listed under DET-12.

## Update 26 Dec 2026: accounts, pasted bills and the deployment files

This section replaces the rows above where they differ. "Before going live" items 2 and 6 are done, and item 3 is done
in CI but not on a server.

| Area | State |
|---|---|
| Per-person accounts, Google sign-in, sessions, ownership | Built and tested against a stand-in for Google. **A real Google sign-in has never been done** |
| Google sign-in in the deployment | The API reaches Google's token address through its own proxy and nothing else |
| TLS, the real proxy chain, throttling behind it, logs | Started in CI with a local certificate: `scripts/edge_smoke.sh` |
| Caddy and Trivy | Pinned by digest. The official Caddy 2.11.9 image failed our scan (known holes in Go, two libraries and system packages), so `docker/edge.Dockerfile` builds the same source with patched parts, locked by hash |
| Review findings | Still 38 of 41. DET-04, DET-12 and SEC-06 have not been accepted by name |

**Verdict: ready to put on a staging server for invited people. Not live, and not ready for the public.** Left before the
public: a host, a domain and secrets (owner); a real Google sign-in; scheduled off-site backups with a restore drill; alerts;
bill reading measured on real bills; a privacy notice and terms; and the owner's approval, since `docs/scope-and-ethics.md`
allows no public launch today. The Chrome button works only with a copy on the same computer.
