# CheckoutLens report API (Phase 6)

Read-only FastAPI service over the audit database. Architecture §2, §6.

| Route | Returns |
|---|---|
| `GET /healthz` | `{"status": "ok"}` (no token) |
| `GET /v1/audits?limit=50` | Recent audits with observed-finding and guard-event counts |
| `GET /v1/audits/{id}` | The audit session (§6.1): coverage, summary, guard-event count, disclaimer |
| `GET /v1/audits/{id}/report` | The full report: findings with evidence, guard-events panel, disclaimer |
| `GET /v1/audits/{id}/guard-events` | Guard-events panel data |
| `GET /v1/evidence/{id}` | An evidence crop (PNG), only if it still matches its SHA-256 and has not expired |

Rules:
- Every `/v1` route needs `Authorization: Bearer $CL_ADMIN_TOKEN` (single admin token for the MVP, 32+ characters). Without it, the app refuses to start.
- Routes take IDs only. Nothing here accepts a URL or starts a browser; audits are run by the worker.
- A report is served only if it passes its checks: the fixed disclaimer, no banned wording, and evidence for every observed finding. Otherwise the API returns 500 and does not show the report.
- Reports read only rows of a run's completed attempt.

Run locally (not deployed; deployment is Phase 12 and needs owner approval):

```
pip install -r api/requirements.txt
DATABASE_URL=... CL_ARTEFACT_ROOT=./artefacts CL_ADMIN_TOKEN=... \
  uvicorn --factory checkoutlens_api.app:create_app --app-dir api --host 127.0.0.1
```
