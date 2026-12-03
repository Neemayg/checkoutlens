# Phase 3, step 1: egress proxy evaluation

*Date: 3 Dec 2026 · Status: **approved by the owner (3 Dec 2026) and verified in CI** (G3 network tests, run #18; see docs/phase-3.md). Image pinned by digest.*

The rule from the approved plan: evaluate existing, maintained proxies first, and build no custom proxy unless none fits. The proxy is the primary network boundary (architecture §9), so a bug in it is a single point of failure for SSRF.

## Requirements (from architecture §9 and tests T3.8–T3.16)
| # | Requirement |
|---|---|
| R1 | Host allowlist, deny by default |
| R2 | Resolve DNS itself, check **every** returned address, connect to the **checked** IP (no second lookup), so DNS rebinding can't work |
| R3 | Refuse non-public IPv4: 0/8, 10/8, 100.64/10, 127/8, 169.254/16, 172.16/12, 192.0.0/24, 192.168/16, 198.18/15, 224/4, 240/4, broadcast |
| R4 | Refuse non-public IPv6: ::1, ::, fc00::/7, fe80::/10, ff00::/8, IPv4-mapped, NAT64, 6to4/Teredo forms that embed IPv4 |
| R5 | Cover HTTPS (CONNECT), plain HTTP and WebSockets; every redirect is a new request and is checked again |
| R6 | Dev-only exception for exactly one internal host (the PatternLab Compose service), absent from every other profile |
| R7 | Maintained, permissive licence, runnable as a pinned container, non-root |

## Options
| Option | Fit | Verdict |
|---|---|---|
| **Stripe Smokescreen v1.0.1** (Go, MIT) | Built for exactly this job (SSRF-safe egress). Meets R1–R7 by its source code (below). Active: commits up to 2 Dec 2026; v1.0.1 tagged 25 Nov 2026 on the stable `v1` line, which gets security and major bug fixes. Signed-provenance images at `ghcr.io/stripe/smokescreen`, built on distroless, running as uid 65532 | **Recommended** |
| Squid | Mature and maintained, and its `dst` ACLs act on the IP it resolved. But no built-in handling of IPv6 forms that embed IPv4 (NAT64, 6to4, Teredo), and the config is large and easy to get subtly wrong | Possible fallback |
| Envoy (dynamic forward proxy + RBAC) | Capable, but heavy to configure for a solo project, and its private-IP filtering on resolved addresses needs careful extra setup | Too complex |
| mitmproxy with a custom addon | The SSRF logic would be our own Python code, so it's effectively a custom proxy | Rejected (custom) |
| Custom Python CONNECT proxy | Allowed only if nothing existing fits. Something does | Rejected |

## How Smokescreen v1.0.1 meets each requirement (from reading its source at tag v1.0.1)
| Req | Evidence in the code |
|---|---|
| R1 | YAML ACL with an `enforce` action: only `allowed_domains` pass; global deny list beats allow. Clients without a role fall to the `default` service when `allow_missing_role` is set, so we use one enforced default service per profile |
| R2 | `resolveTCPAddr` resolves and classifies each answer; `dialContext` dials `ResolvedAddr` (the checked IP). If the dial target differs, it re-runs the full safe-resolve check rather than dialling unchecked. The same dial path serves CONNECT and plain-HTTP requests |
| R3 | Refuses anything that isn't global unicast (loopback, link-local incl. 169.254.169.254, multicast, unspecified, broadcast), RFC 1918 private ranges and 100.64/10. **Gap:** Go treats 0.0.0.0/8 (except 0.0.0.0), 192.0.0.0/24, 198.18.0.0/15 and 240.0.0.0/4 as public. **Fix:** add them with `--deny-range` |
| R4 | Refuses ::1, link-local, multicast, fc00::/7 (covers AWS `fd00:ec2::254`), and IPv6 forms embedding IPv4 (NAT64 `64:ff9b::/96` and `64:ff9b:1::/48`, 6to4 `2002::/16`, Teredo `2001::/32`). IPv4-mapped addresses are converted to IPv4 and then checked |
| R5 | CONNECT and absolute-form HTTP both go through the checked dial path. A redirect is a new browser request, so it is checked again. WebSockets from Chromium go through CONNECT |
| R6 | `unsafe_ip_filter_bypassed_domains` bypasses the IP check for named hosts only (the ACL still applies). Only the dev config file will list the PatternLab service name; the default config won't, which is what T3.16 checks |
| R7 | MIT, 1.4k stars, active, non-root distroless image; we pin the image by digest |

## Things the proxy can't cover, which we handle elsewhere
- **Chromium never proxies loopback by default.** Unless told otherwise it connects to `localhost`, `127.0.0.1` and `[::1]` directly. That would bypass the proxy for the runner container's own ports. The browser launch must use the bypass rule `<-loopback>`, and T3.9 must include loopback targets. Playwright's own handling of this rule will be verified by test, not assumed.
- **Encoded IPv4 forms** (`2130706433`, `0x7f.1`, `127.1`): Chromium normalises these to `127.0.0.1` before sending, so the proxy sees and refuses the normal form. T3.11 checks this end to end.
- **WebRTC and QUIC** don't use the HTTP proxy. They are turned off by Chromium flags, and the runner network has no direct route anyway (Phase 0, T0.4).
- **The request guard** (L3–L5: navigation allowlist, method policy, order/payment denylist) is our own Python code and stays a separate layer behind the proxy.

## What has not been verified yet (honestly)
- I could not run Smokescreen in this workspace: v1.0.1 needs Go 1.26, the workspace has 1.24, and neither a toolchain download nor ghcr.io is reachable. **Everything above comes from reading the source.** Real behaviour is proven only by the G3 tests T3.8–T3.16, run against the pinned image on your Mac and in CI.
- The image digest will be recorded when it is first pulled on your Mac (`docker pull ghcr.io/stripe/smokescreen:v1.0.1`).
- Earlier advisories (CVE-2022-29188, CVE-2022-24825) affected versions before 0.0.4 and are fixed in v1.0.1.

## Decision needed
Adopt **Smokescreen v1.0.1** (image pinned by digest), configured with:
- an enforced default ACL per profile;
- extra `--deny-range` entries for 0.0.0.0/8, 192.0.0.0/24, 198.18.0.0/15 and 240.0.0.0/4;
- an explicit deny for `metadata.google.internal`;
- the PatternLab service name in `unsafe_ip_filter_bypassed_domains` in the dev profile only.

If any of T3.8–T3.16 fails against it, the fallback is Squid, evaluated the same way, before any custom code.
