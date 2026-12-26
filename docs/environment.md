# Environment configuration reference

Every variable the code or the Compose files read. **Secret** values must never be committed, logged or put in examples; the examples below use placeholders only. Generate real values on the machine that needs them.

| Variable | Used by | Purpose | Required | Default | Class |
|---|---|---|---|---|---|
| `POSTGRES_USER` | db, migrate, API/worker DSN | Database role name | No | `checkoutlens` | Non-secret |
| `POSTGRES_DB` | same | Database name | No | `checkoutlens` | Non-secret |
| `POSTGRES_PASSWORD` | same | Database password | **Yes** (Compose refuses to start without it) | none | **Secret** |
| `DATABASE_URL` | API, worker, eval CLI | Connection string. Built by Compose from the three above; set by hand only outside Compose | **Yes** | none | **Secret** (contains the password) |
| `CL_MIGRATOR_DB_PASSWORD` | migrate service | Password of the `cl_migrator` role (owns the schema; runs migrations). 16+ characters, different from every other password | **Yes** | none | **Secret** |
| `CL_API_DB_PASSWORD` | API | Password of `cl_api` (the API's database role). 16+ characters | **Yes** | none | **Secret** |
| `CL_WORKER_DB_PASSWORD` | worker | Password of `cl_worker` (the worker's database role). 16+ characters | **Yes** | none | **Secret** |
| `CL_ADMIN_TOKEN` | API | The setup key. Bearer token for scripts; on the sign-in page it opens the one local owner account, but only until Google sign-in is configured. The API refuses to start if shorter than 32 characters | **Yes** | none | **Secret** |
| `CL_GOOGLE_CLIENT_ID` | API | Google OAuth client ID. Setting it turns Google sign-in on and the setup key off for people. See `docs/google-sign-in.md` | No | empty (setup key) | Non-secret |
| `CL_GOOGLE_CLIENT_SECRET` | API | The client's secret. With a client ID but no secret, the API refuses to start | With a client ID | empty | **Secret** |
| `CL_ADMIN_EMAILS` | API | Comma-separated Google addresses that may sign in and see the admin page. At least one is needed with a client ID | With a client ID | empty | Personal data |
| `CL_ALLOWED_EMAILS` | API | Comma-separated Google addresses that may sign in as ordinary users. Everyone else is turned away | No | empty | Personal data |
| `CL_PUBLIC_URL` | API | The address people open; Google sends them back to it. Must be https unless it is this computer; https also marks the session cookie Secure. The deployment overlay sets it from `CL_EDGE_HOST` | No | `http://127.0.0.1:8080` | Non-secret |
| `CL_SIGNIN_PROXY` | API | Proxy used only to ask Google who signed in. The deployment overlay sets it, because the API has no internet route there | No | empty (direct) | Non-secret |
| `CL_TRUSTED_PROXIES` | API | Comma-separated IPs/CIDRs of reverse proxies whose `X-Forwarded-For` is believed, for sign-in throttling. Empty means the header is never read. A bad entry stops start-up | No | empty | Non-secret |
| `CL_BROWSER_TOKEN` | browser container (as the control path), Compose (builds the worker's URL) | Credential for the browser control connection; the server refuses to start with fewer than 32 characters | **Yes** in the stack | none | **Secret** |
| `CL_BROWSER_WS` | worker and its run child | Where to find the browser: `ws://browser:3000/<CL_BROWSER_TOKEN>`. When set, Chromium is not started locally. Scrubbed from stored error text | Set by Compose | unset (local Chromium, used by tests and the G3 gate) | **Secret** (contains the token) |
| `CL_CHROMIUM_SANDBOX` | browser container | `1` starts Chromium with its own sandbox and fails if it cannot. Set by Compose; do not switch it off for untrusted pages | Set by Compose | off | Non-secret |
| `CL_BROWSER_PORT` | browser container | Port of the browser server inside its private network (never published) | No | `3000` | Non-secret |
| `CL_ARTEFACT_ROOT` | API (read-only), worker (write) | Directory holding evidence artefacts | No | `artefacts` (Compose: `/artefacts`) | Non-secret (the contents are private) |
| `CL_JOURNEYS_DIR` | worker | Directory of journey definitions | No | `journeys` | Non-secret |
| `CL_PROXY_SERVER` | browser container (and worker spec) | URL of the egress proxy the browser must use. In the stack it is read by the browser container, which fixes it server-side | Yes in Compose (`http://proxy:4750`) | empty | Non-secret |
| `CL_PROFILE` | worker | `dev` (PatternLab only), `production` (nothing allowed until a target is reviewed), `test` | No | `production` | Non-secret |
| `CL_LEASE_S` | worker | Seconds a job lease lasts before another worker may take it | No | queue default | Non-secret |
| `CL_HEARTBEAT_S` | worker | Seconds between lease heartbeats; keep well below `CL_LEASE_S` | No | queue default | Non-secret |
| `CL_SHUTDOWN_GRACE_S` | worker | On a stop signal, seconds a running audit may still finish before it is handed back to the queue. Keep below the container's stop grace period (90 s) | No | `60` | Non-secret |
| `CL_RETRY_BACKOFF_S` | worker | Seconds before a failed audit is retried, multiplied by the attempt number | No | `30` | Non-secret |
| `CL_MAINTENANCE_EVERY_S` | worker | Seconds between retention sweeps | No | `600` | Non-secret |
| `CL_TEXT_RETENTION_S` | worker | How long page text (step records and quoted evidence text) is kept in the database after an audit finishes | No | `2592000` (30 days) | Non-secret |
| `CL_ARTEFACT_OWNER` | `scripts/restore.sh` | `uid:gid` to own the restored evidence files | No | unset | Non-secret |
| `CL_RESTORE_ACCEPT_LOSS`, `CL_RESTORE_WITHOUT_SIDECAR` | `scripts/restore.sh` | `1` restores a backup that records lost evidence, or one without its checksum file. Set by a person for one restore, never by default | No | unset | Non-secret, **restricted** |
| `CL_RUN_TIMEOUT_S` | worker | Hard limit for one browser run | No | `720` | Non-secret |
| `PATTERNLAB_PROFILE` | PatternLab | `dev` or `production` (both serve the development scenarios; neither serves the `/__traps` test pages, which need `test`. Held-out scenarios need the switch below in every profile) | No | `production` | Non-secret |
| `PATTERNLAB_GST_MODE` | PatternLab | `inclusive` or exclusive tax display of the demo store | No | `inclusive` | Non-secret |
| `CL_TRUSTED_HOSTNAME`, `CL_EDGE_HOST` | deployment files only | Public hostname for TLS (see `deploy/`) | For deployment | none | Non-secret |
| `CHECKOUTLENS_ALLOW_HELDOUT` | eval CLI only | `1` lets the evaluation harness load held-out scenarios. Never set it for the API, worker or CI | No | unset | Non-secret, **restricted** |
| `CL_TEST_FAULT`, `CL_UPDATE_GOLDEN` | tests only | Fault injection and golden-file refresh. Ignored unless the profile is `test` or a test run | No | unset | Non-secret, tests only |

## Rules
- Real values live in `.env` (local) or the host's secret store (deployment). `.env` is git-ignored; the hygiene check and the secret scan in CI fail on committed credentials.
- The browser container receives **only** `CL_PROXY_SERVER` and `CL_BROWSER_TOKEN`. The worker's browser-driving child process does **not** receive `DATABASE_URL`, `CL_ADMIN_TOKEN` or the Postgres credentials (`child_env` in `worker/checkoutlens_worker/main.py`).
- Generate the token with `python3 -c "import secrets; print(secrets.token_urlsafe(36))"` and the database password the same way.
- Rotating `CL_ADMIN_TOKEN`: change it and restart the API. Scripts need the new value. It does not end sessions that are already open; they last up to 7 days, or until sign-out.

## Example (placeholders only)
```
POSTGRES_USER=checkoutlens
POSTGRES_DB=checkoutlens
POSTGRES_PASSWORD=<generate-your-own>
CL_MIGRATOR_DB_PASSWORD=<generate-your-own-16+-chars>
CL_API_DB_PASSWORD=<generate-your-own-16+-chars>
CL_WORKER_DB_PASSWORD=<generate-your-own-16+-chars>
CL_ADMIN_TOKEN=<generate-your-own-32+-chars>
CL_BROWSER_TOKEN=<generate-your-own-32+-chars>
CL_GOOGLE_CLIENT_ID=<your-client-id>            # optional, with the three below
CL_GOOGLE_CLIENT_SECRET=<your-client-secret>
CL_ADMIN_EMAILS=<your-google-address>
CL_ALLOWED_EMAILS=
CL_PUBLIC_URL=http://127.0.0.1:8080
CL_TRUSTED_PROXIES=172.30.10.0/24      # deployment only: the reverse proxy's network
```
