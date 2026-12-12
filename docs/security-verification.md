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
| Worker container shares `app_net` with the database while running the browser | **Review item, see below.** Not blocked by network rules, only by the browser being told to use the proxy | Open (owner decision) |

## 4. Payment protections
| Check | How | Status |
|---|---|---|
| Journeys stop at the order summary; payment is simulated | Journey definitions; deny list on payment and final cancel paths; guard events 0 in `stack_smoke.sh` | Auto |
| Test-only evidence: no real card or personal data entered | PatternLab uses fixed fake data; `test_t3_21_prefilled_input_masked` | Auto |

## 5. Evidence privacy
| Check | How | Status |
|---|---|---|
| No cookies or auth secrets stored; JSON bodies and URL queries redacted | `test_t3_17…19` | Auto |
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
| Backups and restore of the database and artefacts | Not designed yet | Open |

## 9. Dependency and supply chain
| Check | How | Status |
|---|---|---|
| Base images pinned by digest where used (Postgres, Playwright); Caddy pinned by tag only | Compose and Dockerfiles | Auto/Partial. Pin the Caddy digest before deployment |
| Python dependencies pinned | `requirements*.txt` | Auto |
| Vulnerability scan of dependencies and images | **No scanner is wired into CI**, and installs are blocked in this workspace | Open |
| Dependency updates | Not possible offline | Open |

## 10. Held-out data isolation
| Check | How | Status |
|---|---|---|
| Held-out scenarios loadable only by `eval/` with `CHECKOUTLENS_ALLOW_HELDOUT=1`; CI never sets it | `tests/test_heldout_guard.py`, `check_heldout_isolation.py` | Auto |

## Compose network layout review (owner review item)
Findings from reading `docker-compose.yml`, `docker-compose.stack.yml` and `deploy/docker-compose.prod.yml`:

1. **Good:** `runner_net` and `app_net` are internal; the only way out for the browser is the Smokescreen proxy; the database publishes nothing; PatternLab is read-only with all capabilities dropped; the API drops all capabilities and mounts artefacts read-only.
2. **Gap (needs your decision):** the worker container sits on both `app_net` (database) and `runner_net`, and the browser runs inside that same container. Chromium is told to use the proxy, but nothing at the network level stops a compromised browser from opening a direct connection to the database host. Mitigations already in place: the browser child no longer receives the database URL or token. **Stronger fix, an architecture change:** split the browser executor into its own container on `runner_net` only, passing specs and results through a shared volume. This is a genuinely new architectural change, so it is **not made without your approval**.
3. **Minor:** `web_net` is not internal (publishing a port needs that), so the API container has a route out. The API makes no outbound requests, but a network egress rule on the host would be a good extra layer.
4. **Deployment overlay:** adds `edge_net` (edge and API only) with a pinned subnet so the API can trust exactly one proxy address.
