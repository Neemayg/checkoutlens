# Egress proxy: Stripe Smokescreen v1.0.1

Chosen in `docs/phase-3/proxy-evaluation.md`. It is the browser's only network
path (architecture §9): it checks the host against the ACL, resolves DNS itself,
refuses every non-public address and connects to the address it checked.

| Profile | Config | Allowed hosts |
|---|---|---|
| `prod/` (default) | no IP-filter exceptions | none until a target is reviewed and added |
| `dev/` | `patternlab` may use its private Compose address (the only exception) | `patternlab` |
| `signin/` | no IP-filter exceptions. Used only by the deployment's `signin-proxy`, never by the browser | `oauth2.googleapis.com` |
| `test/` | as dev, plus fixture names under `ssrf.test` and a fake resolver for the G3 tests | `patternlab`, `*.ssrf.test` |

Clients have no TLS certificates, so `allow_missing_role: true` applies the
ACL's enforced `default` rule to every request. Refused requests get HTTP 407.

Extra deny ranges cover addresses Go treats as public: 0.0.0.0/8,
192.0.0.0/24, 198.18.0.0/15 and 240.0.0.0/4.
