# CheckoutLens API and dashboard (Phases 6–7)

FastAPI service over the audit database, and host of the dashboard (`/ui`). Architecture §2, §6, §14.

| Route | Returns |
|---|---|
| `GET /healthz` | `{"status": "ok"}` (no token) |
| `GET /v1/audits?limit=50` | Recent audits with observed-finding and guard-event counts |
| `GET /v1/audits/{id}` | The audit session (§6.1): coverage, summary, guard-event count, disclaimer |
| `GET /v1/audits/{id}/report` | The full report: findings with evidence, guard-events panel, disclaimer |
| `GET /v1/audits/{id}/guard-events` | Guard-events panel data |
| `GET /v1/evidence/{id}` | An evidence crop (PNG), only if it still matches its SHA-256 and has not expired |
| `GET /v1/targets` | Targets, with `can_audit` (enabled PatternLab targets only) |
| `GET /v1/patternlab/scenarios` | The 55 PatternLab development scenarios (held-out ones are never listed) |
| `POST /v1/audits` | Queue an audit: `{target_id, scenario_id, devices}` plus an `Idempotency-Key` header. PatternLab dev scenarios only |
| `POST /v1/findings/{id}/reviews` | Record a review: `agree_observed`, `disagree_false_positive` or `needs_more_evidence`, with an optional note |
| `GET /ui/` | The dashboard (static HTML/CSS/JS, no third-party code) |

Rules:
- Every `/v1` route needs `Authorization: Bearer $CL_ADMIN_TOKEN` (single admin token for the MVP, 32+ characters). Without it, the app refuses to start.
- Routes take IDs only. Nothing here accepts a URL or starts a browser; audits are queued for the worker. Unknown request fields are refused.
- A report is served only if it passes its checks: the fixed disclaimer, no banned wording, and evidence for every observed finding. Otherwise the API returns 500 and does not show the report.
- Reports read only rows of a run's completed attempt.
- A review records a person's judgement and never changes a finding. Notes with legal-conclusion wording are refused.
- The dashboard has its own Content-Security-Policy: same-origin scripts and styles only, no inline code. It renders every API value as text, keeps the token in the tab's sessionStorage only, and fetches evidence images with the token.

Register the PatternLab target once: `DATABASE_URL=... python3 scripts/seed_patternlab_target.py http://patternlab:8000`.

Run locally (not deployed; deployment is Phase 12 and needs owner approval):

```
pip install -r api/requirements.txt
DATABASE_URL=... CL_ARTEFACT_ROOT=./artefacts CL_ADMIN_TOKEN=... \
  uvicorn --factory checkoutlens_api.app:create_app --app-dir api --host 127.0.0.1
```
