# Egress proxy (Phase 3)

The `proxy` service in `docker-compose.yml` is a **placeholder** that forwards nothing.

In Phase 3 it becomes the browser's only network path. It must:
- resolve DNS itself and check every resolved IPv4/IPv6 address;
- reject private, loopback, link-local, CGNAT, multicast, reserved and cloud-metadata addresses, including IPv4-mapped IPv6 and encoded forms;
- connect to the address it checked (pinning), so DNS rebinding can't swap it;
- enforce the per-target host allowlist.

**Decision:** existing, maintained SSRF-aware egress proxies are evaluated first. A custom proxy is written only if none meets the test list T3.9–T3.16, and only with a written justification.
