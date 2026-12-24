# Security verification checklist

Repeatable acceptance checks. **Auto** = enforced by a test or script in CI on every push (named below). **Manual** = a person or a deployment-time check. **Open** = known gap, not yet covered. Nothing here is a third-party audit; none has been done.

Run all automated checks: `ruff check . && mypy && pytest`, `python scripts/check_repo_hygiene.py`, `python scripts/check_heldout_isolation.py`, and in CI the `docker-g0`, `docker-g3`, `docker-stack` jobs.

## 1. Authentication
| Check | How | Status |
|---|---|---|
| API refuses to start without a token of 32+ characters | `test_app_refuses_to_start_without_a_strong_token` | Auto |
| Every `/v1` route needs the token; constant-time compare | `test_every_v1_route_needs_the_token`; `hmac.compare_digest` in `auth` | Auto |
| Auth errors are generic (no hint whether the token or scheme was wrong) | `test_throttle_memory_is_bounded_and_errors_stay_generic` | Auto |
| Token never appears in logs | `test_requests_are_logged_without_secrets_or_ids` | Auto |
| Single shared admin token: no per-user accounts, no roles | Design limit. Fine for one operator; **Open** before more than one person uses a deployment | Open |

## 2. Authorization and API surface
| Check | How | Status |
|---|---|---|
| Routes take IDs, never URLs (no server-side fetch of user input) | `test_routes_take_ids_not_urls`; audit requests with a `url` field get 422 (also in `stack_smoke.sh`) | Auto |
| Only enabled PatternLab targets and dev scenarios can be audited | `test_only_enabled_patternlab_targets_can_be_audited`, `test_scenario_list_is_dev_only` | Auto |
| Reviews cannot change findings; legal-conclusion wording refused | `test_review_is_recorded_and_shown_without_changing_the_finding`, `test_bad_reviews_are_refused` | Auto |
| Report served only if it passes the wording and evidence rules | `test_report_with_banned_wording_is_not_served`, `test_observed_finding_without_evidence_is_not_served` | Auto |
| Database access from the API is read-only except the audit and review writes | `conn.read_only = True` on read routes | Auto (by tests); **Manual** review of the writing routes before deployment |

## 3. SSRF and egress
| Check | How | Status |
|---|---|---|
| Browser can reach only allow-listed hosts; redirects, iframes, DNS rebinding, private ranges blocked | G3 gate: `tests/g3/` probe + canary, `docker-g3` CI job, `test_t3_guard.py` (`traps_blocked`, `blocks_foreign_iframe`) | Auto |
| Request guard policy (methods, paths, deny list incl. payment and account-cancel finals) | `worker/tests/test_policy.py`, guard-event count asserted 0 on real audits | Auto |
| Egress proxy config has no open allow-list in prod profile | `tests/test_proxy_config.py` | Auto |
| Third-party targets disabled | `proxy/dev` allows `patternlab` only; `check_deploy_config.sh` asserts the deployment keeps it | Auto |
| Browser child cannot read the database URL or sign-in token from its environment | `test_browser_child_does_not_inherit_database_or_sign_in_secrets` | Auto |
| The browser runs in its own container: no database, API or worker route, no database or sign-in secrets, no published port | `tests/test_stack_topology.py` (static) and `scripts/stack_isolation.sh` (against the running stack, CI): probes from inside the browser container to `db`, `api`, `worker` ports and the internet all fail; the proxy refuses `example.com`, `db`, `api`, `worker`; its environment holds no secret; no published ports | Auto |
| Control connection is private, authenticated and restricted | Internal `ctl_net` shared only with the worker; URL path is a 32+ character token; wrong path refused; API container cannot resolve the browser; the worker listens on no port; `test_p13_remote_browser.py` | Auto |
| Browser crash does not break the worker | `stack_isolation.sh` kills the browser mid-audit: the browser restarts, the worker keeps running, the interrupted audit reaches a terminal state, and the next audit succeeds | Auto |

## 4. Payment protections
| Check | How | Status |
|---|---|---|
| Journeys stop at the order summary; payment is simulated | Journey definitions; deny list on payment and final cancel paths; guard events 0 in `stack_smoke.sh` | Auto |
| Test-only evidence: no real card or personal data entered | PatternLab uses fixed fake data; `test_t3_21_prefilled_input_masked` | Auto |

## 5. Evidence privacy
| Check | How | Status |
|---|---|---|
| No cookies or auth secrets stored; JSON bodies and URL queries redacted | `test_t3_17…19` | Auto |
| Names and addresses removed from stored text and blacked out in screenshots; prices, items and offers survive | `worker/tests/test_pii_redaction.py`. Limits: `docs/independent-review.md`, DET-12 | Auto |
| Prefilled inputs masked in screenshots; no traces for third parties | `test_t3_20`, `test_t3_21` | Auto |
| Every artefact has an expiry and a SHA-256; tampered or expired evidence refused | `test_every_artefact_has_expiry_and_hash`, `test_tampered_evidence_is_refused`, `test_expired_evidence_is_refused` | Auto |
| Evidence paths cannot leave the artefact root | `test_evidence_path_outside_the_root_is_refused` | Auto |
| Logs carry IDs, counts and fixed categories only (API and worker) | `test_requests_are_logged_without_secrets_or_ids`, `test_job_log.py` | Auto |
| Repository cannot contain secrets, browser data, cookies or traces | `check_repo_hygiene.py`, `test_hygiene.py`, `secret-scan` CI job | Auto |

## 6. Rate limiting
| Check | How | Status |
|---|---|---|
| Repeated failed sign-ins return 429 with `Retry-After`; the right token also waits | `test_repeated_failed_sign_ins_are_throttled` | Auto |
| Correct sign-ins never count as failures | `test_correct_sign_ins_never_count_as_failures` | Auto |
| `X-Forwarded-For` ignored unless the peer is a trusted proxy; read from the right; garbage stops the walk | `api/tests/test_clientip.py` | Auto |
| Spoofed forwarding header cannot dodge the throttle, with or without a trusted proxy | `test_spoofed_forwarding_header_does_not_dodge_the_throttle`, `test_trusted_proxy_separates_clients_and_ignores_forged_prefixes` | Auto |
| Throttle memory is bounded (1000 client keys; 32 forwarded hops) | `test_throttle_memory_is_bounded_and_errors_stay_generic`, `test_ipv6_and_oversized_headers` | Auto |
| Audit queue limit per target | `test_queue_limit_per_target` | Auto |
| The throttle is per API process and in memory: it resets on restart and is not shared between replicas | Design limit; run one API replica, or move counts to the database before scaling | Open |
| Real proxy chain (Caddy to API) verified end to end | Needs a running deployment | **Manual**, at deployment |

## 7. Session management
| Check | How | Status |
|---|---|---|
| No server-side sessions or cookies; the token lives in the browser tab's `sessionStorage` only | `dashboard` code review; browser tests | Auto (browser tests), Manual (review) |
| Dashboard CSP: same-origin scripts and styles, no inline code, no `innerHTML` | `test_dashboard_is_served_with_its_own_csp`, hostile-text browser test | Auto |
| Security headers on every response (CSP, nosniff, frame, referrer) | `SECURITY_HEADERS` and header tests | Auto |
| Token rotation procedure documented | `docs/environment.md` | Manual |
| No logout endpoint to invalidate a token | Tokens do not expire; rotate by changing `CL_ADMIN_TOKEN` | Open |

## 8. Transport and deployment
| Check | How | Status |
|---|---|---|
| Deployment overlay parses; only the edge publishes publicly; trusted proxy is the edge address; proxy stays on the PatternLab-only allow-list | `scripts/check_deploy_config.sh` (CI, config only, nothing started) | Auto |
| TLS certificate issued and renewed; HSTS present | Caddy at first start | **Manual**, at deployment |
| Database not published; volumes private | `check_deploy_config.sh` | Auto |
| Backups and restore of the database and artefacts | `scripts/backup.sh`, `scripts/restore.sh`; round trip, wrong passphrase, damaged file, missing checksum and lost evidence in `scripts/stack_backup_test.sh` (CI). See `docs/backup-recovery.md` | Auto. Off-site copies and the schedule are **Manual**, at deployment |

## 9. Dependency and supply chain
| Check | How | Status |
|---|---|---|
| Base images pinned by digest where used (Postgres, Playwright); Caddy pinned by tag only | Compose and Dockerfiles | Auto/Partial. Pin the Caddy digest before deployment |
| Python dependencies pinned | `requirements*.txt` | Auto |
| Vulnerability scan of dependencies and images | `pip-audit` on every requirements file and Trivy on every image, on each push and weekly (`scheduled-scan.yml`) | Auto. A new advisory turns CI red until it is fixed; no exceptions are configured |
| Dependency updates | Made by hand. Dependabot was removed on 20 Dec 2026 and returns only under an agreed policy. All Python packages, direct and indirect, are locked with hashes (`docs/reproducible-builds.md`) | Open |

## 10. Held-out data isolation
| Check | How | Status |
|---|---|---|
| Held-out scenarios loadable only by `eval/` with `CHECKOUTLENS_ALLOW_HELDOUT=1`; CI never sets it | `tests/test_heldout_guard.py`, `check_heldout_isolation.py` | Auto |

## Compose network layout review (browser split done)
Owner approved the split on 12 Dec 2026. Resulting topology:

```
 api ──app_net── db        worker ──app_net── db
                           worker ──ctl_net(internal)── browser ──runner_net(internal)── proxy ──egress_net── allow-listed hosts
                                                                              └─────────── patternlab
 edge ──edge_net── api     (deployment overlay only)
```
1. The browser is on `runner_net` (proxy, PatternLab) and `ctl_net` (the worker). It has no route to the database, the API, the edge or the internet, and no secrets other than its own control token.
2. The worker is on `app_net` and `ctl_net`. It runs no browser, listens on nothing, has all capabilities dropped, and reads PatternLab price history through the browser, not directly.
3. The proxy is unchanged: Smokescreen dev profile, PatternLab only. Request guards, allow-lists and payment/cancel deny lists live in the worker's runner code and still apply; the proxy flags (`--disable-quic`, WebRTC policy) are now fixed inside the browser container.
4. Residual points: `web_net` is not internal (a published port needs that), so the API container has an outbound route though it makes no outbound calls. Docker has no per-container firewall inside a shared network, so the worker being unreachable depends on it listening on nothing, which the CI check asserts.

## Held-out PatternLab access control (change F)

- PatternLab mounts held-out stores (`/s/<id>/`) only when `CHECKOUTLENS_ALLOW_HELDOUT=1` is set when the
  app is created. Without it a held-out id is not routed and falls through to the generic store (no
  held-out content). Loaders and ground-truth functions already refused without the switch (DET-03).
- `patternlab/tests/test_g2_heldout_access.py` checks the mounted paths (case, encoded and traversal
  variants), the loaders, the manifest functions, that only the exact value `1` enables it, and that both
  batches (A: seven scenarios, B: `holdb`) still exist and are untouched.
- `scripts/check_heldout_isolation.py` now scans every text file outside `docs/`, `claude/` and
  PatternLab's own data (compose files, Dockerfiles, shell, CI), and also flags imports of the serving
  and ground-truth functions.
- Held-out results are not used for detector tuning. Batch A was locked before any detector existed.
  Batch B was written after the v2 detectors and the extractor's label dictionary contains fee names
  that were added before batch B existed, so batch results are weaker evidence than batch A: treat them
  as a regression check, not as an unbiased accuracy estimate. A later batch should be written by
  someone other than the detector author.


## Change A, B, C, D verification (review follow-up)

- **A** `worker/tests/test_a_guard_redirects.py`: benign chain; chain to a deny-listed path; encoded and
  name targets; redirect loop stops; 307 POST replay blocked and never reaches the server; POST then 303
  to GET allowed; sub-resource redirect; WebSocket never connects. Since `51602dc`
  each response is also checked before the browser follows it. Residual: cross-process frames and
  workers rely on the first-hop probe and the egress proxy.
- **B/C** `tests/test_stack_topology.py` and `scripts/stack_isolation.sh` (in CI): read-only root, all
  capabilities dropped, no-new-privileges, not privileged, memory and pid limits, no write to the root
  filesystem, worker image has no `.env`, `.git`, docs, deploy, api, db or tests and its code is read-only.
  The Chromium sandbox is on and checked on the running processes (`docs/browser-sandbox.md`).
- **D** `tests/test_db_roles.py` against real PostgreSQL: privilege matrix equals the designed one for
  every table, DDL and role changes refused, the worker's own claim, heartbeat, delete and sweep SQL run
  as `cl_worker`, migrations run down and up as the owner role, pre-existing databases are handed over,
  weak or shared passwords stop the runner. `scripts/stack_backup_test.sh` checks ownership and per-role
  access after a restore.
- Evidence: CI run for `b5e5fe7`, 7/7 jobs green.
