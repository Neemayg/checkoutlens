# ruff: noqa: E501
"""Metrics: the text format and the label discipline (runs without the web framework)."""

import re

from checkoutlens_api.metrics import Metrics


def test_render_has_counters_histograms_and_gauges() -> None:
    m = Metrics()
    m.observe("/v1/audits/{audit_id}", 200, 0.03)
    m.observe("/v1/audits/{audit_id}", 404, 0.3)
    m.auth_failures, m.throttled = 3, 1
    text = m.render({"queued": 2, "dead": 1}, {"succeeded": 5}, 12.5, 1)
    assert 'checkoutlens_http_requests_total{route="/v1/audits/{audit_id}",status="2xx"} 1' in text
    assert 'checkoutlens_http_requests_total{route="/v1/audits/{audit_id}",status="4xx"} 1' in text
    assert 'checkoutlens_http_request_seconds_bucket{route="/v1/audits/{audit_id}",le="0.05"} 1' in text
    assert "checkoutlens_auth_failures_total 3" in text and "checkoutlens_auth_throttled_total 1" in text
    assert 'checkoutlens_jobs{state="queued"} 2' in text and 'checkoutlens_jobs{state="leased"} 0' in text
    assert "checkoutlens_oldest_queued_job_seconds 12.5" in text
    assert "checkoutlens_expired_leases 1" in text


def test_no_ids_addresses_or_tokens_can_become_labels() -> None:
    m = Metrics()
    for i in range(2000):                      # an attacker varying the "route"
        m.observe(f"/x/{i}", 404, 0.001)
    assert len(m.requests) <= 502              # hard cap on label combinations
    text = m.render({}, {}, None, 0)
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", text)


def test_db_down_still_renders_the_request_counters() -> None:
    m = Metrics()
    m.observe("/v1/audits", 200, 0.02)
    text = m.render({}, {}, None, 0, db_up=False)
    assert "checkoutlens_db_up 0" in text
    assert 'checkoutlens_http_requests_total{route="/v1/audits",status="2xx"} 1' in text
    assert "checkoutlens_jobs" not in text


def test_db_up_is_one_when_the_database_answers() -> None:
    assert "checkoutlens_db_up 1" in Metrics().render({}, {}, None, 0)
