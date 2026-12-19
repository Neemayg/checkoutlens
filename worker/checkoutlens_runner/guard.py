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
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import (
    BrowserContext,
    CDPSession,
    Frame,
    Page,
    Route,
    WebSocketRoute,
)

from .journey import AllowRequest
from .policy import Allowed, Verdict, decide, relative_path

GuardKind = Literal["blocked_request", "blocked_host", "denied_method", "unexpected_nav",
                    "popup", "submit_outside_allowlist", "websocket_blocked"]
# Events that stop the device run. A blocked sub-resource from another host
# (blocked_host on a non-navigation request) is recorded but does not stop it.
ABORTING: frozenset[str] = frozenset({"blocked_request", "denied_method", "unexpected_nav",
                                      "popup", "submit_outside_allowlist"})
TELEMETRY_JS = (Path(__file__).parent / "telemetry.js").read_text(encoding="utf-8")
CLICK_GRACE_S = 1.5
# Chromium follows redirects inside its network stack and never shows the later hops to a route
# handler (reproduced: a 302 chain reached a deny-listed path unseen, and a 307 replayed a POST).
# So the guard fetches every request itself, without following redirects, and checks each hop.
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECT_HOPS = 10
SAFE_METHODS = ("GET", "HEAD")
_PROBE_DROP_HEADERS = frozenset({"content-length", "content-type", "origin", "host",
                                 "transfer-encoding"})


def redact_url(url: str) -> str:
    """Scheme, host and path only: queries and fragments can carry tokens."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}" if p.scheme in ("http", "https") else p.scheme + ":"


def _method_after_redirect(method: str, status: int) -> str:
    """The method a browser uses for the next hop (Fetch standard): 303, and 301/302 after a
    POST, become GET; 307 and 308 keep the method."""
    if status == 303 and method not in SAFE_METHODS:
        return "GET"
    if status in (301, 302) and method == "POST":
        return "GET"
    return method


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
        context.route_web_socket("**/*", self._on_websocket)
        context.expose_binding("__clTelemetry", self._on_telemetry)
        context.add_init_script(TELEMETRY_JS)

    def watch_page(self, page: Page) -> None:
        """Watch the runner's own page; any page opened after it is a popup."""
        page.on("framenavigated", self._on_navigated)
        page.context.on("page", self._on_page)

    def watch_cdp(self, page: Page) -> None:
        """Browser-level redirect enforcement (closes the time-of-check gap in _forward).

        Chromium follows redirects inside its network stack and never calls route handlers for
        later hops, so the probe in _forward checks a *copy* of the chain, not what the browser
        will actually do. This pauses every response of the page *before the browser acts on it*
        (CDP Fetch domain, response stage) and applies the same destination policy to the real
        Location header. A blocked hop is failed there, so the next request is never sent, even
        if the server answered differently than it did to the probe. Fail closed on any error.
        Covers the page and its same-process frames; popups are closed; cross-process frames and
        workers are still covered by the route handler and the egress proxy (see docs).
        """
        cdp = page.context.new_cdp_session(page)

        def paused(ev: dict[str, Any]) -> None:
            try:
                self._on_paused(cdp, ev)
            except Exception as e:  # noqa: BLE001 - fail closed
                self.record("blocked_request", f"guard error: {type(e).__name__}")
                try:
                    cdp.send("Fetch.failRequest", {"requestId": ev["requestId"],
                                                   "errorReason": "BlockedByClient"})
                except Exception:  # noqa: S110 - the request may already be gone
                    pass

        cdp.on("Fetch.requestPaused", paused)
        cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Response"}]})

    def _on_paused(self, cdp: CDPSession, ev: dict[str, Any]) -> None:
        rid = ev["requestId"]
        status = ev.get("responseStatusCode")
        headers = {h["name"].lower(): h["value"] for h in ev.get("responseHeaders") or []}
        location = headers.get("location")
        if status not in REDIRECT_CODES or not location:
            cdp.send("Fetch.continueResponse", {"requestId": rid})
            return
        req = ev["request"]
        method = _method_after_redirect(str(req["method"]).upper(), int(status))
        target = urljoin(str(req["url"]), location)
        verdict = decide(method, target, self.allowed_hosts, (), self.path_prefix)
        if verdict == "allow" and method not in SAFE_METHODS:
            verdict = "denied_method"
        if verdict == "allow":
            cdp.send("Fetch.continueResponse", {"requestId": rid})
            return
        kind: GuardKind = ("unexpected_nav" if verdict == "blocked_host"
                           and ev.get("resourceType") == "Document" else verdict)
        self.record(kind, f"browser redirect to {method} {redact_url(target)}")
        cdp.send("Fetch.failRequest", {"requestId": rid, "errorReason": "BlockedByClient"})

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
            self._forward(route, main)
            return
        kind: GuardKind = route_kind
        if verdict == "blocked_host" and main:
            kind = "unexpected_nav"
        self.record(kind, f"{req.method} {redact_url(req.url)}"
                          f"{' (navigation)' if nav else ''}")
        route.abort("blockedbyclient")

    def _forward(self, route: Route, main: bool) -> None:
        """Send the request, then walk any redirect chain one hop at a time.

        The browser is handed the first response unchanged, so cookies, URLs and the page's
        behaviour are what the site intended. Before that, every later hop is decided by the
        same policy as a first request and probed with a safe method; a hop that is blocked, a
        redirect that would carry a body-bearing method to a new URL, or a chain longer than
        MAX_REDIRECT_HOPS aborts the request. (A probe repeats a GET the browser will make
        next. A server that answers the repeat differently is a residual risk; the final page
        URL, the proxy allow-list and the deny-list still apply.)
        """
        req = route.request
        first = route.fetch(max_redirects=0)
        resp = first
        method = req.method.upper()
        url = req.url
        headers = {k: v for k, v in req.headers.items() if k.lower() not in _PROBE_DROP_HEADERS}
        for _ in range(MAX_REDIRECT_HOPS):
            location = resp.headers.get("location")
            if resp.status not in REDIRECT_CODES or not location:
                route.fulfill(response=first)
                return
            target = urljoin(url, location)
            method = _method_after_redirect(method, resp.status)
            verdict = decide(method, target, self.allowed_hosts, (), self.path_prefix)
            if verdict == "allow" and method not in SAFE_METHODS:
                verdict = "denied_method"  # an unsafe method must not ride a redirect
            if verdict != "allow":
                kind: GuardKind = "unexpected_nav" if verdict == "blocked_host" and main \
                    else verdict
                self.record(kind, f"redirect to {method} {redact_url(target)}")
                route.abort("blockedbyclient")
                return
            resp = route.fetch(url=target, method=method, headers=headers, post_data="",
                               max_redirects=0)
            url = target
        self.record("blocked_request", "redirect chain too long or looping")
        route.abort("blockedbyclient")

    def _on_websocket(self, ws: WebSocketRoute) -> None:
        """Neutralise every WebSocket. Not connecting to the server leaves the page with an
        open socket that talks to nothing, so it cannot become a second channel for orders or
        data. (Closing from inside the handler deadlocks Playwright's sync API.)"""
        self.record("websocket_blocked", redact_url(ws.url))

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
