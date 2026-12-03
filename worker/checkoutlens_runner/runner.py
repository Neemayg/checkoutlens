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

from .capture import ArtefactStore, NetworkLog, capture_snapshot
from .guard import GuardEvent, RequestGuard
from .journey import Journey
from .launch import new_context
from .policy import relative_path
from .redact import redact_url
from .walls import Wall, detect_wall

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
    capture_patterns: tuple[str, ...] = ()   # regexes of paths whose JSON bodies are kept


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
    network: list[object] = field(default_factory=list)
    artefacts: list[dict[str, object]] = field(default_factory=list)
    trace_written: bool = False


class GuardStop(Exception):
    pass


class WallStop(Exception):
    def __init__(self, wall: Wall) -> None:
        super().__init__(wall)
        self.wall = wall


def _path(url: str) -> str:
    return urlsplit(url).path or "/"


def _rel(url: str, prefix: str) -> str | None:
    return relative_path(_path(url), prefix)


class DeviceRun:
    def __init__(self, browser: Browser, journey: Journey, target: Target, device: str,
                 store: ArtefactStore | None = None, trace: bool = False) -> None:
        self.journey, self.target, self.device, self.store = journey, target, device, store
        # Traces hold full network and DOM detail: PatternLab only (architecture §11).
        self.trace = trace and target.kind == "patternlab" and store is not None
        self.context = new_context(browser, device)
        if self.trace:
            self.context.tracing.start(screenshots=False, snapshots=True)
        self.netlog = NetworkLog(tuple(re.compile(p) for p in target.capture_patterns))
        self.context.set_default_timeout(ACTION_TIMEOUT_MS)
        self.prefix = urlsplit(target.base_url).path.rstrip("/")
        self.guard = RequestGuard(target.allowed_hosts, self.prefix)
        self.guard.install(self.context)
        self.page: Page = self.context.new_page()
        self.guard.watch_page(self.page)
        self.page.on("response", self.netlog.on_response)
        self.result = DeviceResult(device=device)
        self._next_wall_check = 0.0
        self.deadline = time.monotonic() + DEVICE_TIMEOUT_S

    def _check(self, walls: bool = False) -> None:
        if self.guard.aborted is not None:
            raise GuardStop()
        if time.monotonic() > self.deadline:
            raise TimeoutError("device run exceeded 5 minutes")
        if walls or time.monotonic() >= self._next_wall_check:
            self._next_wall_check = time.monotonic() + 1.0
            if self.page.url.startswith("http"):
                wall = detect_wall(self.page, _path(self.page.url))
                if wall is not None:
                    raise WallStop(wall)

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
        def at() -> bool:
            rel = _rel(self.page.url, self.prefix)
            return rel is not None and bool(rx.fullmatch(rel))
        return at

    def _visible(self, role: str, name: str) -> Callable[[], bool]:
        loc = self._locator(role, name)
        return lambda: bool(loc.count() > 0 and loc.first.is_visible())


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
                    expect = "^" + re.escape(_rel(self.page.url, self.prefix) or "/") + "$"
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
                self._check(walls=True)
                stage = step.stage or stage
                rec = StepRecord(idx, step.op, stage, redact_url(self.page.url), time.time())
                if step.op == "snapshot":
                    rec.snapshot = capture_snapshot(self.page, self.store, idx)
                    self._check()
                self.result.steps.append(rec)
            self.result.boundary_reached = stage == self.journey.boundary
            self.result.status = "succeeded" if self.result.boundary_reached else "partial"
        except GuardStop:
            self.result.status = "partial"
            ev = self.guard.aborted
            self.result.failure_reason = f"guard: {ev.kind}" if ev else "guard"
        except WallStop as w:
            # Automated mode never signs in or attempts a CAPTCHA: stop here.
            self.result.status = "partial"
            self.result.failure_reason = w.wall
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
            self.result.network = list(self.netlog.records)
            try:
                if self.trace and self.store is not None:
                    path = self.store.root / self.store.rel / "trace.zip"
                    self.context.tracing.stop(path=str(path))
                    self.store.write("trace", "trace.zip", path.read_bytes(), contains_trace=True)
                    self.result.trace_written = True
            except PlaywrightError:
                pass
            if self.store is not None:
                self.result.artefacts = self.store.manifest()
            try:
                self.context.close()
            except PlaywrightError:
                pass
        return self.result


def run_device(browser: Browser, journey: Journey, target: Target, device: str,
               store: ArtefactStore | None = None, trace: bool = False) -> DeviceResult:
    return DeviceRun(browser, journey, target, device, store, trace).run()
