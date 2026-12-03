"""Run one journey on one device (architecture §3). Stops at the boundary.

The runner only performs the journey's allowlisted operations. Every step runs
under the request guard; any aborting guard event stops the device run, which
is then `partial`. Timeouts: 30 s per action, 60 s per step, 5 min per device.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Browser, Page
from playwright.sync_api import Error as PlaywrightError

from .guard import GuardEvent, RequestGuard, redact_url
from .journey import Journey
from .launch import new_context

ACTION_TIMEOUT_MS = 30_000
STEP_TIMEOUT_S = 60
DEVICE_TIMEOUT_S = 300
POLL_MS = 100

Status = Literal["succeeded", "partial", "failed"]


@dataclass(frozen=True)
class Target:
    base_url: str               # e.g. http://patternlab:8000 (no trailing slash)
    allowed_hosts: frozenset[str]
    kind: Literal["patternlab", "own_site", "third_party_public"] = "patternlab"


@dataclass
class StepRecord:
    idx: int
    op: str
    stage: str | None
    url: str
    ts: float
    snapshot: dict[str, object] | None = None


@dataclass
class DeviceResult:
    device: str
    status: Status = "failed"
    boundary_reached: bool = False
    steps: list[StepRecord] = field(default_factory=list)
    guard_events: list[GuardEvent] = field(default_factory=list)
    failure_reason: str = ""


class GuardStop(Exception):
    pass


def _path(url: str) -> str:
    return urlsplit(url).path or "/"


class DeviceRun:
    def __init__(self, browser: Browser, journey: Journey, target: Target, device: str) -> None:
        self.journey, self.target, self.device = journey, target, device
        self.context = new_context(browser, device)
        self.context.set_default_timeout(ACTION_TIMEOUT_MS)
        self.guard = RequestGuard(target.allowed_hosts)
        self.guard.install(self.context)
        self.page: Page = self.context.new_page()
        self.guard.watch_page(self.page)
        self.result = DeviceResult(device=device)
        self.deadline = time.monotonic() + DEVICE_TIMEOUT_S

    def _check(self) -> None:
        if self.guard.aborted is not None:
            raise GuardStop()
        if time.monotonic() > self.deadline:
            raise TimeoutError("device run exceeded 5 minutes")

    def _wait_until(self, done: Callable[[], bool], what: str,
                    timeout_s: float = ACTION_TIMEOUT_MS / 1000) -> None:
        end = time.monotonic() + timeout_s
        while not done():
            self._check()
            if time.monotonic() > end:
                raise TimeoutError(f"timed out waiting for {what}")
            self.page.wait_for_timeout(POLL_MS)
        self._check()

    def _locator(self, role: str, name: str):  # type: ignore[no-untyped-def]
        return self.page.get_by_role(role, name=name, exact=True)  # type: ignore[arg-type]

    def _at_path(self, rx: re.Pattern[str]) -> Callable[[], bool]:
        return lambda: bool(rx.fullmatch(_path(self.page.url)))

    def _visible(self, role: str, name: str) -> Callable[[], bool]:
        loc = self._locator(role, name)
        return lambda: bool(loc.count() > 0 and loc.first.is_visible())

    def _snapshot(self) -> dict[str, object]:
        return {"title": self.page.title(),
                "aria": self.page.locator("body").aria_snapshot()}

    def run(self) -> DeviceResult:
        stage: str | None = None
        try:
            for idx, step in enumerate(self.journey.steps):
                step_end = time.monotonic() + STEP_TIMEOUT_S
                clicking = step.op == "click"
                expect = step.expect_nav
                if step.op == "goto" and expect is None:
                    expect = "^" + re.escape(_path(step.url)) + "$"
                if step.op == "reload":
                    expect = "^" + re.escape(_path(self.page.url)) + "$"
                self.guard.begin_step(idx, step.allow_requests, expect, clicking)
                self._check()
                if step.op == "goto":
                    self.page.goto(self.target.base_url + step.url, wait_until="load")
                elif step.op == "reload":
                    self.page.reload(wait_until="load")
                elif step.op == "click":
                    self._locator(step.role, step.name).click()
                    if step.expect_nav:
                        rx = re.compile(step.expect_nav)
                        self._wait_until(self._at_path(rx), f"navigation to {step.expect_nav}")
                        self.page.wait_for_load_state("load")
                    self.guard.end_click()
                elif step.op == "fill":
                    self._locator(step.role, step.name).fill(step.value)
                elif step.op == "select":
                    self._locator(step.role, step.name).select_option(step.value)
                elif step.op in ("check", "uncheck"):
                    loc = self._locator(step.role, step.name)
                    loc.check() if step.op == "check" else loc.uncheck()
                elif step.op == "wait_for":
                    loc = self._locator(step.role, step.name)
                    self._wait_until(self._visible(step.role, step.name),
                                     f"{step.role} {step.name!r}")
                elif step.op == "new_session_probe":
                    pass  # timer probes arrive with the urgency detector (Phase 5)
                if time.monotonic() > step_end:
                    raise TimeoutError(f"step {idx + 1} exceeded {STEP_TIMEOUT_S} s")
                self._check()
                stage = step.stage or stage
                rec = StepRecord(idx, step.op, stage, redact_url(self.page.url), time.time())
                if step.op == "snapshot":
                    rec.snapshot = self._snapshot()
                    self._check()
                self.result.steps.append(rec)
            self.result.boundary_reached = stage == self.journey.boundary
            self.result.status = "succeeded" if self.result.boundary_reached else "partial"
        except GuardStop:
            self.result.status = "partial"
            ev = self.guard.aborted
            self.result.failure_reason = f"guard: {ev.kind}" if ev else "guard"
        except (TimeoutError, PlaywrightError) as e:
            if self.guard.aborted is not None:
                self.result.status = "partial"
                self.result.failure_reason = f"guard: {self.guard.aborted.kind}"
            else:
                self.result.status = "failed"
                self.result.failure_reason = type(e).__name__ + ": " + str(e).splitlines()[0][:200]
        finally:
            # L1: nothing runs after the boundary snapshot; the context is discarded
            # (no cookies or storage state are ever exported).
            self.result.guard_events = list(self.guard.events)
            try:
                self.context.close()
            except PlaywrightError:
                pass
        return self.result


def run_device(browser: Browser, journey: Journey, target: Target, device: str) -> DeviceResult:
    return DeviceRun(browser, journey, target, device).run()
