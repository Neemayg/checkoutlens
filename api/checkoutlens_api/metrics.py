# ruff: noqa: E501
"""Prometheus-format metrics. Low cardinality by construction: labels are route templates,
status classes and fixed state names, never IDs, paths, addresses or tokens."""

from __future__ import annotations

import threading
from collections import defaultdict

BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
JOB_STATES = ("queued", "leased", "done", "dead")
RUN_STATUSES = ("queued", "running", "succeeded", "partial", "failed")


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")[:80]


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: dict[tuple[str, str], int] = defaultdict(int)
        self.buckets: dict[str, list[int]] = defaultdict(lambda: [0] * (len(BUCKETS) + 1))
        self.dur_sum: dict[str, float] = defaultdict(float)
        self.auth_failures = 0
        self.throttled = 0

    def observe(self, route: str, status: int, seconds: float) -> None:
        with self._lock:
            if len(self.requests) > 500 and (route, f"{status // 100}xx") not in self.requests:
                route = "other"                    # hard cap on label combinations
            self.requests[(route, f"{status // 100}xx")] += 1
            self.dur_sum[route] += seconds
            row = self.buckets[route]
            for i, b in enumerate(BUCKETS):
                if seconds <= b:
                    row[i] += 1
            row[-1] += 1

    def render(self, jobs: dict[str, int], runs: dict[str, int],
               oldest_queued_s: float | None, expired_leases: int, db_up: bool = True) -> str:
        out: list[str] = []

        def metric(name: str, kind: str, help_: str) -> None:
            out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} {kind}")

        with self._lock:
            metric("checkoutlens_http_requests_total", "counter", "Requests by route template and status class")
            for (route, cls), n in sorted(self.requests.items()):
                out.append(f'checkoutlens_http_requests_total{{route="{_esc(route)}",status="{cls}"}} {n}')
            metric("checkoutlens_http_request_seconds", "histogram", "Request duration by route template")
            for route, row in sorted(self.buckets.items()):
                for i, b in enumerate(BUCKETS):
                    out.append(f'checkoutlens_http_request_seconds_bucket{{route="{_esc(route)}",le="{b}"}} {row[i]}')
                out.append(f'checkoutlens_http_request_seconds_bucket{{route="{_esc(route)}",le="+Inf"}} {row[-1]}')
                out.append(f'checkoutlens_http_request_seconds_sum{{route="{_esc(route)}"}} {self.dur_sum[route]:.4f}')
                out.append(f'checkoutlens_http_request_seconds_count{{route="{_esc(route)}"}} {row[-1]}')
            metric("checkoutlens_auth_failures_total", "counter", "Rejected sign-ins")
            out.append(f"checkoutlens_auth_failures_total {self.auth_failures}")
            metric("checkoutlens_auth_throttled_total", "counter", "Sign-ins refused by the throttle")
            out.append(f"checkoutlens_auth_throttled_total {self.throttled}")
        metric("checkoutlens_db_up", "gauge", "1 if the database answered for this scrape")
        out.append(f"checkoutlens_db_up {1 if db_up else 0}")
        if not db_up:      # the in-process counters above are still worth having during an outage
            return "\n".join(out) + "\n"
        metric("checkoutlens_jobs", "gauge", "Jobs by state")
        for st in JOB_STATES:
            out.append(f'checkoutlens_jobs{{state="{st}"}} {jobs.get(st, 0)}')
        metric("checkoutlens_audit_runs", "gauge", "Audit runs by status")
        for st in RUN_STATUSES:
            out.append(f'checkoutlens_audit_runs{{status="{st}"}} {runs.get(st, 0)}')
        metric("checkoutlens_oldest_queued_job_seconds", "gauge",
               "Age of the oldest queued job (0 if none): a stuck or missing worker shows here")
        out.append(f"checkoutlens_oldest_queued_job_seconds {oldest_queued_s or 0:.1f}")
        metric("checkoutlens_expired_leases", "gauge",
               "Leased jobs whose lease has run out (a worker died and nobody has reclaimed it yet)")
        out.append(f"checkoutlens_expired_leases {expired_leases}")
        return "\n".join(out) + "\n"
