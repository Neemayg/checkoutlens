"""Worker job log: fixed fields only, never error text, tokens or paths."""

import json
import time
import uuid

from checkoutlens_worker import queue
from checkoutlens_worker.main import log_job


def _job() -> queue.Job:
    return queue.Job(id=uuid.uuid4(), run_id=uuid.uuid4(), target_id="patternlab",
                     attempt=2, max_attempts=3)


def test_job_log_has_the_agreed_fields(capsys) -> None:  # type: ignore[no-untyped-def]
    job = _job()
    line = log_job(job, "queued", "infrastructure", time.monotonic() - 1.5)
    assert capsys.readouterr().out.strip() == line
    d = json.loads(line)
    assert set(d) == {"event", "job_id", "run_id", "target", "attempt", "max_attempts",
                      "status", "will_retry", "error_category", "ms"}
    assert d["job_id"] == str(job.id) and d["attempt"] == 2 and d["max_attempts"] == 3
    assert d["status"] == "queued" and d["will_retry"] is True
    assert d["error_category"] == "infrastructure" and d["ms"] >= 1500


def test_committed_job_has_no_category_and_no_retry() -> None:
    d = json.loads(log_job(_job(), "committed", None, time.monotonic()))
    assert d["error_category"] is None and d["will_retry"] is False


def test_log_cannot_carry_free_text(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # The log function takes no error string at all; category comes from a fixed set.
    import inspect
    assert list(inspect.signature(log_job).parameters) == ["job", "outcome", "category", "started"]


def test_browser_child_does_not_inherit_database_or_sign_in_secrets() -> None:
    from checkoutlens_worker.main import child_env
    env = {"DATABASE_URL": "postgresql://u:p@db/x", "CL_ADMIN_TOKEN": "t" * 40,
           "POSTGRES_PASSWORD": "p", "PATH": "/usr/bin", "CL_PROXY_SERVER": "http://proxy:4750"}
    out = child_env(env)
    assert out == {"PATH": "/usr/bin", "CL_PROXY_SERVER": "http://proxy:4750"}


def test_browser_endpoint_is_scrubbed_from_stored_errors() -> None:
    from checkoutlens_worker.main import scrub
    env = {"CL_BROWSER_WS": "ws://browser:3000/" + "k" * 40}
    msg = f"connect failed: ws://browser:3000/{'k' * 40} (and {'k' * 40} alone)"
    out = scrub(msg, env)
    assert "k" * 40 not in out and "[redacted]" in out
    assert scrub("nothing here", {}) == "nothing here"
