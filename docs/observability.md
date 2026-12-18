# Observability

## API
- `GET /metrics` (bearer token required) returns Prometheus text. Nothing in it is an identifier,
  path, address or token. Labels are route templates, status classes and fixed state names; the
  number of label combinations is hard-capped.
- Metrics: `checkoutlens_http_requests_total`, `checkoutlens_http_request_seconds` (histogram),
  `checkoutlens_auth_failures_total`, `checkoutlens_auth_throttled_total`, `checkoutlens_jobs{state}`,
  `checkoutlens_audit_runs{status}`, `checkoutlens_oldest_queued_job_seconds`, `checkoutlens_expired_leases`.
- Logs: one JSON line per request (method, route template, status, ms, request id).
- `GET /readyz` checks the database and returns a generic 503 when it is down.

## Worker
The worker listens on nothing by design, so its health is read from the database gauges above and
its JSON log: one line per attempt with `job_id`, `run_id`, `target`, `attempt`, `max_attempts`,
`status`, `will_retry`, `error_category` (fixed set) and `ms`.

## Browser container
No metrics. A crash is visible as a worker `error_category: infrastructure` and a container restart
count; recovery is tested in CI.

## Suggested alerts (not deployed)
| Condition | Why |
|---|---|
| `checkoutlens_oldest_queued_job_seconds` above 10 minutes | worker or browser is down or stuck |
| `checkoutlens_expired_leases` above 0 for 5 minutes | a worker died holding a job |
| rate of `checkoutlens_auth_failures_total` rising | guessing against the admin token |
| 5xx share of `checkoutlens_http_requests_total` above 2% | API fault |
| `/readyz` failing | database unreachable |

No scraper, dashboard or alert rule is deployed; these are definitions to wire up at deployment.
