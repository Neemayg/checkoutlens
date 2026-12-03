"""Repository-wide pytest hook: on GitHub Actions, report each failing test as a
workflow annotation, which can be read without access to the raw logs. Test
data is synthetic, so messages carry no personal data or secrets."""

import os
import sys

import pytest


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" or not report.failed:
        return
    longrepr = str(report.longrepr)
    lines = [ln for ln in longrepr.splitlines() if ln.startswith("E ")][:12]
    detail = "\n".join(lines) or longrepr[-1500:]
    message = _escape(f"{report.nodeid}\n{detail[:3000]}")
    sys.__stdout__.write(f"\n::error title=pytest {report.when} failed::{message}\n")
    sys.__stdout__.flush()
