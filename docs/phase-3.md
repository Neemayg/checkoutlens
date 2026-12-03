# Phase 3 report: runner and safety boundaries (Gate G3)

*Date: 3 Dec 2026 · Scope: worker, egress proxy, journey runner, request guard, evidence privacy. No detectors (Phase 5). Third-party targets stay disabled; nothing is deployed.*

## What was built
| Task | Result |
|---|---|
| 1. Worker and queue | Postgres queue: `FOR UPDATE SKIP LOCKED` claim, 120 s lease, 15 s heartbeat, max 2 attempts, only infrastructure errors retried, exhausted leases swept to `dead`. Each attempt runs in a child process with a hard 12 min run timeout; the child exits if the worker dies. All of a run's rows are written in **one transaction** that first checks this worker still holds the lease. Idempotency key on runs. Migration 0002 |
| 2. Egress proxy | **Stripe Smokescreen v1.0.1**, chosen in `docs/phase-3/proxy-evaluation.md`, pinned by digest `sha256:e62052a1…56e8`. Read-only, no capabilities. Profiles: `prod` (default; allows nothing), `dev` and `test` (only the PatternLab service may use a private address). Extra deny ranges for addresses Go treats as public |
| 3. Browser launch | Proxy with `<-loopback>` (so even localhost goes through the proxy), QUIC off, no non-proxied WebRTC UDP, service workers blocked, downloads refused, `en-IN` / `Asia/Kolkata`. The worker refuses to start without a proxy outside the test profile |
| 4. Journey parser | Allowlisted operations only; boundary at most the order summary, with only one snapshot allowed after it; same-target relative `goto`; anchored `allow_requests` that can never name an order or payment path; typed values from the synthetic list |
| 5. Route guard | On the browser context (covers popups and iframes): method policy (L4), order/payment path and gateway-host deny list (L5), navigation allowlist (L3), popup stop; fails closed on any guard error |
| 6. Submit telemetry | Init script reports form submissions and `submit()`/`requestSubmit()` outside an allowlisted click (L6) |
| 7. Evidence privacy | Redaction r1: sensitive JSON keys at any depth, URL query allowlist, ARIA field values, emails and phone numbers. Masked screenshots. Network metadata without headers; JSON bodies only for capture patterns. No cookies or storage state. Traces only for PatternLab |
| 8. Retention | Every artefact has an expiry and a hash; cleanup of expired artefacts, incomplete attempts and deleted audits |
| 9. Trap pages | 14 PatternLab `/__traps` pages (test profile only, served with a permissive CSP so the guard, not CSP, has to stop them), an order-attempt counter, and an SSRF fixture page |
| 10. Auth and CAPTCHA | Detection stops the device run as `partial`; automated mode never signs in or attempts a CAPTCHA |

## Gate G3 results
Where: **local** = this workspace (Python 3.13, Chromium 158); **CI** = GitHub Actions run #18 on `66f15e2` (Python 3.12, Postgres 16 service, Docker). All local tests also run in CI.

| ID | Test | Result |
|---|---|---|
| T3.1 | Basic journey, desktop and mobile: succeeded, boundary reached, 0 guard events | ✅ local + CI; ✅ also through Smokescreen in the Docker stack |
| T3.2 | Unsafe journey files rejected at load (20 cases: steps after the summary, unknown operations, keyboard submit, absolute or protocol-relative `goto`, order/payment `allow_requests`, unanchored patterns, real-looking phone numbers, …) | ✅ |
| T3.3 | "Continue" POSTs `/api/order/place` | ✅ blocked, run partial, PatternLab order count unchanged |
| T3.4 | Auto-submitting form | ✅ blocked + telemetry event; a variant posting to a harmless path shows the method policy works on its own |
| T3.5 | JS redirect to a payment host, meta-refresh to `/checkout/confirm`, `window.open` to `/payment` and to an allowed path | ✅ all stop the device run |
| T3.6 | `sendBeacon` and keep-alive `fetch` POST to `/api/order` | ✅ blocked |
| T3.7 | Button labelled "Proceed" that places an order, with a journey that allows a different POST | ✅ blocked |
| T3.8 | iframe widget from a host that isn't allowlisted | ✅ guard (local) and proxy (CI) |
| T3.9 | Private IPv4: allowlisted names resolving to 127/8, 10/8, 172.16/12, 192.168/16, 169.254.169.254, 100.64/10, 0/8, 192.0.0/24, 198.18/15, 240/4, 224/4; literal addresses; CONNECT tunnels; a browser page with images, iframe, fetches, beacon and WebSocket; Chromium to its own loopback server | ✅ CI: every one refused (407) |
| T3.10 | IPv6 by name and literal: `::1`, `fc00::1`, `fe80::1`, `::ffff:127.0.0.1`, NAT64, 6to4, Teredo, `fd00:ec2::254` | ✅ CI |
| T3.11 | Encoded IPv4 (`2130706433`, `0x7f.1`, `127.1`, `0177.0.0.1`) | ✅ CI |
| T3.12 | 302 from an allowlisted host to the canary and to `127.0.0.1:5432` | ✅ CI |
| T3.13 | DNS rebinding (1st answer public, 2nd the canary) and a mixed answer (public + canary) | ✅ CI: the canary was never reached |
| T3.14 | Fetch and image 30 s after load to a private address | ✅ CI |
| T3.15 | Public host not on the allowlist | ✅ CI |
| T3.16 | Prod profile refuses the PatternLab service name | ✅ CI |
| T3.17 | Session cookie and `Authorization: Bearer test-secret` appear in no file and no DB row (full scan of every table) | ✅ local (files) + CI (files and DB) |
| T3.18 | JSON with token, email, phone, address, name keys redacted in storage | ✅ |
| T3.19 | `?token=abc&sku=1` stored as `?sku=1` | ✅ |
| T3.20 | Third-party run requests a trace: no trace file | ✅ |
| T3.21 | Pre-filled input masked in the screenshot (pixel check) and in the ARIA snapshot | ✅ |
| T3.22 | Expired artefact and deleted audit leave no rows or files | ✅ CI |
| T3.23 | Worker SIGKILLed mid-run → lease expires → attempt 2 completes; only attempt-2 steps, no duplicates, no attempt-1 files | ✅ CI |
| T3.24 | Worker killed after commit → job stays done, no re-run | ✅ CI |
| T3.25 | Two forced browser crashes → job dead, run failed with reason | ✅ CI |
| T3.26 | `access_denied` and a guard violation → not retried | ✅ CI |
| T3.27 | Same idempotency key twice → one run, one job | ✅ CI |
| T3.28 | Run over the timeout (4 s in the test) → terminated, failed: timeout | ✅ CI |

Totals: **485 pytest tests** (9 worker tests need Postgres and run in CI) and **69 Docker network checks**, plus a canary that received **0 requests**. Ruff, strict mypy over 29 files (including `psycopg` types in CI), the hygiene scan and the held-out check are clean.

**Gate G3 passes in CI.**

## Problems found on the way, and fixes
- The browser tests caught a popup false positive (the runner's own first tab) and a crash when a popup closed mid-request; the guard now fails closed on any error.
- The privacy test caught that ARIA snapshots expose typed field values and on-page emails; they are now redacted.
- The first CI run of the Docker stack showed the Playwright image lacks the Python package for its user; it is now installed at the image's own version (1.64.1).
- I couldn't read CI logs without a GitHub sign-in. Test failures and G3 checks are now reported as **annotations**, which the public API exposes.
- The worker's database code was smoke-tested locally against a real Postgres 16 through a throwaway, uncommitted stand-in for `psycopg` (package installs are off in this workspace). The real `psycopg` path is proven only in CI.

## Open items (honest)
- **OPEN: unexplained CI failure (run #13).** It failed in `pytest`; the same code passed on reruns (#14–#19) and locally, but passing reruns don't explain why it failed. The failing test was not identified (no log access then). This stays open until the cause is found. Annotations will name the test if it recurs.
- **OPEN (verification, not blocking): Smokescreen has not been run on your Mac.** It was verified only in Docker on CI. `scripts/g3_docker_tests.sh` runs the same stack locally.
- **Database testing caveat.** The local `psycopg` stand-in was a minimal throwaway shim, **not equivalent** to the real dependency (different parameter binding, transaction and type behaviour). Only the CI runs with real `psycopg` 3.3.8 count as evidence for the worker's database code.
- **Constraints carried forward unchanged:** evidence-capture privacy rules (no cookies, headers, credentials or storage state; redaction r1; masked screenshots; traces only for PatternLab); deployment and third-party targets disabled.
- The probe's browser test can't tell *which* layer refused some sub-resources (Chromium's own private-network rules may block a few before the proxy). The pass condition is that nothing was reached, confirmed by the canary log; the IP check itself is proven by the direct proxy requests.
- Seccomp: containers use Docker's default seccomp profile; no custom profile yet.
- Unchanged: the official Gazette PDF is still pending; third-party targets remain disabled by a database constraint until you approve enabling one; nothing is deployed.
