# Deployment configuration (prepared, not executed)

Status: **started only in CI, on a throwaway machine with a local certificate (`scripts/edge_smoke.sh`). Never on a server.** No live deployment happens without the owner's explicit approval. The configuration keeps third-party auditing disabled: the egress proxy stays on the PatternLab-only allow-list, so a hosted instance can audit only the demo store.

## What is in `deploy/`
- `docker-compose.prod.yml`: overlay on the stack. Adds the `edge` service (Caddy, TLS, the only public ports), puts the API and the edge on a private `edge_net` with a pinned subnet, and sets `CL_TRUSTED_PROXIES` to the edge's address so sign-in throttling sees real client addresses.
- `signin-proxy` (in the overlay) and `proxy/signin/`: the API's one way out, to Google's token address only.
- `Caddyfile`: TLS for `CL_EDGE_HOST`, replaces any client-supplied `X-Forwarded-For`, 1 MB request limit, health-checked upstream, JSON logs with `Authorization`, cookies and Google's sign-in code removed.
- `scripts/check_deploy_config.sh`: renders the merged configuration (`docker compose config`, nothing started) and asserts: only the edge publishes publicly, the database publishes nothing, the trusted proxy address, the proxy allow-list and worker profile. Runs in CI.

## Before anyone runs it (owner approval needed)
1. Review the Compose topology in `docs/security-verification.md` (browser isolation is implemented and CI-verified).
2. Provide `POSTGRES_PASSWORD`, `CL_ADMIN_TOKEN` and `CL_BROWSER_TOKEN` (32+ characters each) and `CL_EDGE_HOST` through the host's secret store, not the repository (`docs/environment.md`).
3. For Google sign-in, set the client ID, secret and admin addresses too (`docs/google-sign-in.md`).
4. Schedule `scripts/backup.sh`, choose where off-site copies go, and rehearse `scripts/restore.sh` once (`docs/backup-recovery.md`).
5. Run one API replica only (the sign-in throttle is in memory).
6. Point DNS for `CL_EDGE_HOST` at the host; ports 80 and 443 must be reachable for certificate issuance.

## Command (do not run without approval)
```
docker compose -f docker-compose.yml -f docker-compose.stack.yml -f deploy/docker-compose.prod.yml \
  --profile stack --profile edge up -d --build --wait
```
Then run the manual checks in `docs/security-verification.md` sections 6 and 8 against the live host.

## What this does not give you
No backup schedule or off-site copies, no monitoring or alerting, no protection against heavy traffic beyond the limits above, and no expiry of the setup key.
