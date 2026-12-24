"""Run one journey on one device (architecture §3). Stops at the boundary.

The runner only performs the journey's allowlisted operations. Every step runs
under the request guard; any aborting guard event stops the device run, which
is then `partial`. Timeouts: 30 s per action, 60 s per step, 5 min per device.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from playwright.sync_api import Browser, Page
from playwright.sync_api import Error as PlaywrightError

from checkoutlens_extract.timers import parse_timer

from .capture import EXTRACT_JS, ArtefactStore, NetworkLog, capture_snapshot
from .guard import GuardEvent, RequestGuard
from .journey import Journey
from .launch import new_context
from .pii import is_personal_field
from .policy import relative_path
from .redact import redact_url
from .walls import Wall, detect_wall

ACTION_TIMEOUT_MS = 30_000
PROBE_GAP_S = 4.0     # real time between the two sessions compared for U1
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


GUARD_DRAIN_MS = 250


class DeviceRun:
    def __init__(self, browser: Browser, journey: Journey, target: Target, device: str,
                 store: ArtefactStore | None = None, trace: bool = False,
                 on_stage: Callable[[str], None] | None = None) -> None:
        self.on_stage = on_stage
        self.journey, self.target, self.device, self.store = journey, target, device, store
        self.browser = browser
        # Personal values this journey enters; the page may repeat them (review DET-12).
        self.typed = [s.value for s in journey.steps
                      if s.op == "fill" and is_personal_field(s.name)]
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
        self.guard.watch_cdp(self.page)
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


    # --- timer probe (Phase 5, signals U1-U3) ---------------------------------
    def _read_timer(self, page: Page) -> tuple[int | None, bool, str]:
        """(remaining seconds of the first visible countdown, an 'ended' text shown,
        the offer text around it) as the page shows them now."""
        dom = page.evaluate(EXTRACT_JS)
        remaining, ended, offer = None, False, ""
        for t in dom.get("timers", []):
            if not t.get("visible"):
                continue
            parsed = parse_timer(str(t["text"]), str(t.get("context", "")))
            if parsed and parsed.remaining_s is not None and remaining is None:
                remaining = parsed.remaining_s
                offer = str(t.get("context", "")).replace(str(t["text"]), "").strip()
            if parsed and parsed.ended:
                ended = True
        if not ended and any("ended" in str(t.get("text", "")).lower()
                             for t in dom.get("timers", []) if t.get("visible")):
            ended = True
        prices = sorted(str(a["amount_text"]) for a in dom.get("amounts", [])
                        if a.get("visible") and not a.get("struck"))
        return remaining, ended, offer + " | " + " ".join(prices[:3])

    def _guarded_page(self, clock_at: float | None = None) -> tuple[Any, RequestGuard, Page]:
        """A fresh context with the same guard, proxy and allowlist as the run."""
        ctx = new_context(self.browser, self.device)
        ctx.set_default_timeout(ACTION_TIMEOUT_MS)
        guard = RequestGuard(self.target.allowed_hosts, self.prefix)
        guard.install(ctx)
        page = ctx.new_page()
        guard.watch_page(page)
        guard.watch_cdp(page)
        if clock_at is not None:
            page.clock.install(time=clock_at)
        return ctx, guard, page

    def _probe_visit(self, url: str, clock_at: float | None = None
                     ) -> tuple[Any, RequestGuard, Page]:
        ctx, guard, page = self._guarded_page(clock_at)
        rel = _rel(url, self.prefix) or "/"
        guard.begin_step(self.guard.step.idx, [], "^" + re.escape(rel) + "$", False)
        page.goto(url, wait_until="load")
        page.wait_for_timeout(300)
        return ctx, guard, page

    def _merge_probe_guard(self, guard: RequestGuard) -> None:
        for ev in guard.events:
            self.guard.events.append(ev)
        if guard.aborted is not None:
            raise GuardStop()

    def _timer_probe(self) -> dict[str, Any]:
        """U1: compare implied deadlines of this session and a fresh one a few
        seconds later. U2/U3: in a fresh session with a controlled page clock,
        check the clock actually drives the timer, then jump past its expiry."""
        url = self.page.url
        r_a, _, offer_a = self._read_timer(self.page)
        t_a = time.time()
        if r_a is None:
            return {"status": "no_timer"}
        out: dict[str, Any] = {"status": "probed", "session_a": {"remaining_s": r_a}}
        self.page.wait_for_timeout(int(PROBE_GAP_S * 1000))
        # Does the reading count down within this one session? A static number (a time of
        # day, a fixed label) does not, and must not be reported as a countdown (review DET-08).
        r_a2, _, _ = self._read_timer(self.page)
        waited = time.time() - t_a
        out["session_a"]["after_gap_s"] = r_a2
        out["ticks_within_session"] = (
            r_a2 is not None and 0.5 * waited <= (r_a - r_a2) <= 2 * waited + 2)
        ctx, guard, page = self._probe_visit(url)
        try:
            r_b, _, offer_b = self._read_timer(page)
            t_b = time.time()
        finally:
            ctx.close()
        self._merge_probe_guard(guard)
        out["session_b"] = {"remaining_s": r_b}
        out["gap_s"] = round(t_b - t_a, 1)
        out["deadline_shift_s"] = None if r_b is None else round((t_b + r_b) - (t_a + r_a), 1)
        out["offer_same_across_sessions"] = offer_a == offer_b
        # Controlled clock: a fresh session whose page clock we can move.
        ctx, guard, page = self._probe_visit(url, clock_at=time.time())
        try:
            r0, _, offer0 = self._read_timer(page)
            clock: dict[str, Any] = {"r0": r0}
            if r0 is not None:
                half = max(30, r0 // 2)
                page.clock.fast_forward(half * 1000)
                page.wait_for_timeout(200)
                r1, _, _ = self._read_timer(page)
                # Driven by the page clock if the reading fell by about `half`.
                controlled = r1 is not None and abs((r0 - r1) - half) <= 3
                clock.update({"half_s": half, "r1": r1, "controlled": controlled})
                if controlled:
                    page.clock.fast_forward((r0 - half + 5) * 1000)
                    page.wait_for_timeout(200)
                    r2, ended, offer2 = self._read_timer(page)
                    clock.update({"after_expiry_remaining_s": r2, "ended_shown": ended,
                                  "offer_same_after_expiry": offer2 == offer0})
            out["clock"] = clock
        finally:
            ctx.close()
        self._merge_probe_guard(guard)
        return out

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
                    probe = self._timer_probe()
                if time.monotonic() > step_end:
                    raise TimeoutError(f"step {idx + 1} exceeded {STEP_TIMEOUT_S} s")
                self._check(walls=True)
                if step.stage and step.stage != stage and self.on_stage is not None:
                    self.on_stage(step.stage)
                stage = step.stage or stage
                rec = StepRecord(idx, step.op, stage, redact_url(self.page.url), time.time())
                if step.op == "snapshot":
                    rec.snapshot = capture_snapshot(
                        self.page, self.store, idx, self.typed)
                    self._check()
                elif step.op == "new_session_probe":
                    rec.snapshot = {"timer_probe": probe}
                self.result.steps.append(rec)
            self.result.boundary_reached = stage == self.journey.boundary
            self.result.status = "succeeded" if self.result.boundary_reached else "partial"
        except GuardStop:
            # The stop often comes from one signal (a page submitting a form) just before another
            # (the request that form sends). Give the second a moment to be blocked and recorded
            # too. The guard stays in force, and the run is over either way.
            try:
                self.page.wait_for_timeout(GUARD_DRAIN_MS)
            except PlaywrightError:
                pass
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
               store: ArtefactStore | None = None, trace: bool = False,
               on_stage: Callable[[str], None] | None = None) -> DeviceResult:
    """`on_stage` is told each time the run reaches a new stage (for a progress display)."""
    return DeviceRun(browser, journey, target, device, store, trace, on_stage).run()
