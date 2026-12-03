"""The in-browser request guard (architecture §10, layers L3–L6).

Installed on the browser context, so it also covers popups and iframes. The
egress proxy (L8) is the primary network boundary; this guard is the second
line and is what stops actions inside allowlisted hosts (orders, payments,
unexpected navigations, form submissions).
"""

import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Frame, Page, Route

from .journey import AllowRequest
from .policy import Allowed, Verdict, decide, relative_path

GuardKind = Literal["blocked_request", "blocked_host", "denied_method", "unexpected_nav",
                    "popup", "submit_outside_allowlist"]
# Events that stop the device run. A blocked sub-resource from another host
# (blocked_host on a non-navigation request) is recorded but does not stop it.
ABORTING: frozenset[str] = frozenset({"blocked_request", "denied_method", "unexpected_nav",
                                      "popup", "submit_outside_allowlist"})
TELEMETRY_JS = (Path(__file__).parent / "telemetry.js").read_text(encoding="utf-8")
CLICK_GRACE_S = 1.5


def redact_url(url: str) -> str:
    """Scheme, host and path only: queries and fragments can carry tokens."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}" if p.scheme in ("http", "https") else p.scheme + ":"


@dataclass
class GuardEvent:
    kind: GuardKind
    step_idx: int
    detail: str
    ts: float = field(default_factory=time.time)

    @property
    def aborts(self) -> bool:
        return self.kind in ABORTING


@dataclass
class StepPolicy:
    idx: int = -1
    allows: tuple[Allowed, ...] = ()
    expect_nav: re.Pattern[str] | None = None
    in_click_until: float = 0.0


class RequestGuard:
    def __init__(self, allowed_hosts: frozenset[str], path_prefix: str = "") -> None:
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self.path_prefix = path_prefix
        self.step = StepPolicy()
        self.events: list[GuardEvent] = []
        self._lock = threading.Lock()

    # --- step lifecycle (called by the runner) ---
    def begin_step(self, idx: int, allow_requests: list[AllowRequest],
                   expect_nav: str | None, clicking: bool) -> None:
        self.step = StepPolicy(
            idx=idx,
            allows=tuple(Allowed(a.method, re.compile(a.path)) for a in allow_requests),
            expect_nav=re.compile(expect_nav) if expect_nav else None,
            in_click_until=time.time() + 3600 if clicking else 0.0)

    def end_click(self) -> None:
        if self.step.in_click_until:
            self.step.in_click_until = time.time() + CLICK_GRACE_S

    def expect_navigation(self, path_regex: str | None) -> None:
        self.step.expect_nav = re.compile(path_regex) if path_regex else None

    @property
    def aborted(self) -> GuardEvent | None:
        with self._lock:
            return next((e for e in self.events if e.aborts), None)

    def record(self, kind: GuardKind, detail: str) -> None:
        with self._lock:
            self.events.append(GuardEvent(kind, self.step.idx, detail))

    # --- Playwright wiring ---
    def install(self, context: BrowserContext) -> None:
        context.route("**/*", self._on_route)
        context.expose_binding("__clTelemetry", self._on_telemetry)
        context.add_init_script(TELEMETRY_JS)

    def watch_page(self, page: Page) -> None:
        """Watch the runner's own page; any page opened after it is a popup."""
        page.on("framenavigated", self._on_navigated)
        page.context.on("page", self._on_page)

    def _on_route(self, route: Route) -> None:
        try:
            self._decide_route(route)
        except Exception as e:  # fail closed: never let a request through on an error
            self.record("blocked_request", f"guard error: {type(e).__name__}")
            try:
                route.abort("blockedbyclient")
            except Exception:  # noqa: S110 - the request may already be gone
                pass

    def _decide_route(self, route: Route) -> None:
        req = route.request
        verdict: Verdict = decide(req.method, req.url, self.allowed_hosts, self.step.allows,
                                  self.path_prefix)
        nav = req.is_navigation_request()
        try:
            main = nav and req.frame.parent_frame is None
        except Exception:
            main = nav  # frame already gone (e.g. a closed popup): treat as top-level
        if verdict == "allow" and main and req.method.upper() == "GET":
            if not self._expected(req.url):
                route_kind: GuardKind | None = "unexpected_nav"
            else:
                route_kind = None
        else:
            route_kind = None if verdict == "allow" else verdict
        if route_kind is None:
            route.continue_()
            return
        kind: GuardKind = route_kind
        if verdict == "blocked_host" and main:
            kind = "unexpected_nav"
        self.record(kind, f"{req.method} {redact_url(req.url)}"
                          f"{' (navigation)' if nav else ''}")
        route.abort("blockedbyclient")

    def _on_navigated(self, frame: Frame) -> None:
        if frame.parent_frame is not None:
            return
        if frame.url.startswith("about:"):
            return
        if not self._expected(frame.url):
            self.record("unexpected_nav", f"main frame at {redact_url(frame.url)}")

    def _expected(self, url: str) -> bool:
        rel = relative_path(urlsplit(url).path, self.path_prefix)
        return bool(rel is not None and self.step.expect_nav is not None
                    and self.step.expect_nav.fullmatch(rel))

    def _on_page(self, page: Page) -> None:
        # Journeys never open new windows. A popup is closed and stops the run.
        self.record("popup", "a new window was opened")
        try:
            page.close()
        except Exception:  # noqa: S110 - the popup may already be gone
            pass

    def _on_telemetry(self, source: object, payload: dict[str, str]) -> None:
        if time.time() <= self.step.in_click_until:
            return
        action = payload.get("action", "")
        action = redact_url(action) if "://" in action else action.split("?")[0]
        self.record("submit_outside_allowlist",
                    f"{payload.get('kind')} {payload.get('method', '')} {action}")
