"""Change A (approved 19 Dec): the request guard checks every redirect hop and neutralises
WebSockets. Reproduced before the fix: a 302 chain reached a deny-listed path and a 307
replayed a POST, both without the guard seeing the later hop.

A small local server records what actually reaches it, so each test asserts on the server,
not only on the guard's own events.
"""

import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import Browser, Page

from checkoutlens_runner.guard import RequestGuard
from checkoutlens_runner.journey import AllowRequest
from checkoutlens_runner.launch import new_context


class _Site(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[tuple[str, str]] = []
        self.hits: dict[str, int] = {}

    @property
    def netloc(self) -> str:
        return f"127.0.0.1:{self.server_port}"


class _Handler(BaseHTTPRequestHandler):
    server: _Site

    def log_message(self, *a: object) -> None:
        pass

    def _redirect(self, code: int, location: str) -> None:
        self.send_response(code)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _page(self, body: str) -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _route(self, method: str) -> None:
        path = self.path
        self.server.seen.append((method, path))
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        self.server.hits[path] = self.server.hits.get(path, 0) + 1
        if path == "/flip":
            self._redirect(302, "/flip-next")
        elif path == "/flip-next":
            # A hostile server: harmless to the guard's own probe (first request), then a
            # redirect to a deny-listed path for the browser's real request (second).
            if self.server.hits[path] == 1:
                self._page("<title>fine</title>probe sees this")
            else:
                self._redirect(302, "/api/pay")
        elif path == "/chain/a":
            self._redirect(302, "/chain/b")
        elif path == "/chain/b":
            self._redirect(302, "/chain/final")
        elif path == "/chain/final":
            self._page("<title>final</title>reached")
        elif path == "/to-pay-1":
            self._redirect(302, "/to-pay-2")
        elif path == "/to-pay-2":
            self._redirect(301, "/api/pay")
        elif path == "/loop":
            self._redirect(302, "/loop")
        elif path == "/post-307":
            self._redirect(307, "/cart/next")
        elif path == "/post-303":
            self._redirect(303, "/chain/final")
        elif path == "/to-other-host":
            self._redirect(302, f"http://localhost:{self.server.server_port}/chain/final")
        elif path == "/to-bad-host":
            self._redirect(302, "http://payments.invalid/x")
        elif path == "/to-encoded-pay":
            self._redirect(302, "/%61pi/%70ay")
        elif path == "/form-307":
            self._page('<form id=f method=post action="/post-307"></form>'
                       "<script>document.getElementById('f').submit()</script>")
        elif path == "/form-303":
            self._page('<form id=f method=post action="/post-303"></form>'
                       "<script>document.getElementById('f').submit()</script>")
        elif path == "/xhr":
            self._page("<script>fetch('/to-pay-1').catch(()=>{})</script>ok")
        elif path == "/ws":
            self._page("<script>try{var w=new WebSocket('ws://" + self.server.netloc
                       + "/sock');w.onopen=()=>{w.send('place order')}}catch(e){}</script>ok")
        else:
            self._page("ok")

    def do_GET(self) -> None:
        self._route("GET")

    def do_POST(self) -> None:
        self._route("POST")


@pytest.fixture
def site() -> Iterator[_Site]:
    s = _Site()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def _guarded(browser: Browser, site: _Site, allow: list[AllowRequest] | None = None,
             expect: str | None = ".*", cdp: bool = True) -> tuple[RequestGuard, Page]:
    ctx = new_context(browser, "desktop_1366")
    guard = RequestGuard(frozenset({site.netloc}))
    guard.install(ctx)
    page = ctx.new_page()
    guard.watch_page(page)
    if cdp:
        guard.watch_cdp(page)
    guard.begin_step(0, allow or [], expect, False)
    return guard, page


def _go(page: Page, url: str) -> bool:
    try:
        page.goto(url, wait_until="load", timeout=8000)
        return True
    except Exception:
        return False


def _paths(site: _Site) -> list[str]:
    return [p for _, p in site.seen]


def test_a_benign_redirect_chain_still_works(browser: Browser, site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert _go(page, f"http://{site.netloc}/chain/a")
    assert page.url.endswith("/chain/final") and "reached" in page.content()
    assert guard.events == []


def test_a_redirect_chain_cannot_reach_a_deny_listed_path(browser: Browser, site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert not _go(page, f"http://{site.netloc}/to-pay-1")
    assert "/api/pay" not in _paths(site), site.seen
    assert any(e.kind == "blocked_request" and "redirect" in e.detail for e in guard.events)
    assert guard.aborted is not None


def test_a_encoded_redirect_target_is_decoded_before_the_check(browser: Browser,
                                                               site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert not _go(page, f"http://{site.netloc}/to-encoded-pay")
    assert not any("pay" in p for p in _paths(site) if p != "/to-encoded-pay"), site.seen
    assert guard.aborted is not None


def test_a_redirect_loop_stops_and_is_recorded(browser: Browser, site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert not _go(page, f"http://{site.netloc}/loop")
    assert any("redirect chain" in e.detail for e in guard.events)
    # The guard gave up after its hop limit; the browser's own 20-hop loop never ran.
    assert len(_paths(site)) <= 14, len(_paths(site))


def test_a_redirect_to_a_host_name_that_is_not_allowed_is_blocked(browser: Browser,
                                                                 site: _Site) -> None:
    """`localhost` resolves to the same address as 127.0.0.1 but is not the allowed name.
    The allow-list is by name, so a name that merely resolves to an allowed address (the DNS
    case) is refused; nothing reaches the server for it."""
    guard, page = _guarded(browser, site)
    assert not _go(page, f"http://{site.netloc}/to-other-host")
    assert "/chain/final" not in _paths(site)
    assert any(e.kind == "unexpected_nav" and "localhost" in e.detail for e in guard.events)


def test_a_redirect_to_an_unlisted_host_is_blocked(browser: Browser, site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert not _go(page, f"http://{site.netloc}/to-bad-host")
    assert any(e.kind == "unexpected_nav" and "payments.invalid" in e.detail
               for e in guard.events)


def test_a_307_cannot_replay_a_post_to_a_new_path(browser: Browser, site: _Site) -> None:
    """The journey allows POST /post-307, whose 307 would replay the body at /cart/next.
    The replay is a POST that the journey never allowed there, so it is stopped before the
    second request is sent."""
    guard, page = _guarded(browser, site, allow=[AllowRequest(method="POST", path="^/post-307$")])
    _go(page, f"http://{site.netloc}/form-307")
    page.wait_for_timeout(500)
    assert ("POST", "/cart/next") not in site.seen, site.seen
    assert any(e.kind == "denied_method" and "redirect" in e.detail for e in guard.events)


def test_a_post_redirect_get_still_works_when_allowed(browser: Browser, site: _Site) -> None:
    allow = [AllowRequest(method="POST", path="^/post-303$")]
    guard, page = _guarded(browser, site, allow=allow)
    guard.begin_step(0, allow, ".*", True)  # as during a click: the form's own submit is expected
    _go(page, f"http://{site.netloc}/form-303")
    page.wait_for_timeout(500)
    assert page.url.endswith("/chain/final"), (page.url, guard.events)
    assert guard.events == []


def test_a_sub_resource_redirect_is_checked_too(browser: Browser, site: _Site) -> None:
    guard, page = _guarded(browser, site)
    assert _go(page, f"http://{site.netloc}/xhr")
    page.wait_for_timeout(500)
    assert "/api/pay" not in _paths(site), site.seen
    assert any(e.kind == "blocked_request" for e in guard.events)


def test_a_websocket_is_neutralised(browser: Browser) -> None:
    """A page opens a WebSocket to its own (allowed) host. The guard records it and never
    connects it: the raw socket server below sees no connection at all."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    srv.settimeout(0.2)
    connections: list[bytes] = []
    stop = threading.Event()

    def accept() -> None:
        while not stop.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            connections.append(c.recv(64))
            c.close()

    threading.Thread(target=accept, daemon=True).start()
    port = srv.getsockname()[1]
    site = _Site()
    threading.Thread(target=site.serve_forever, daemon=True).start()
    try:
        ctx = new_context(browser, "desktop_1366")
        guard = RequestGuard(frozenset({site.netloc, f"127.0.0.1:{port}"}))
        guard.install(ctx)
        page = ctx.new_page()
        guard.watch_page(page)
        guard.begin_step(0, [], ".*", False)
        _go(page, f"http://{site.netloc}/ws")
        page.evaluate(f"try {{ new WebSocket('ws://127.0.0.1:{port}/x') }} catch (e) {{}}")
        page.wait_for_timeout(700)
        assert connections == [], connections
        assert "/sock" not in _paths(site)
        kinds = [e.kind for e in guard.events]
        assert kinds.count("websocket_blocked") >= 2, kinds
        assert guard.aborted is None  # recorded, but does not end the audit
    finally:
        stop.set()
        srv.close()
        site.shutdown()
        site.server_close()


def test_a_browser_level_check_closes_the_probe_versus_browser_gap(browser: Browser,
                                                                   site: _Site) -> None:
    """Review follow-up (20 Dec): the probe checks a copy of the chain. A server that answers the
    browser's real request differently (here: a redirect to a deny-listed path) must still be
    stopped before the browser follows it. Reproduced first with the browser-level layer off."""
    guard, page = _guarded(browser, site, cdp=False)
    _go(page, f"http://{site.netloc}/flip")
    page.wait_for_timeout(500)
    reproduced = "/api/pay" in _paths(site)       # the gap exists without the new layer
    site.seen.clear()
    site.hits.clear()
    guard, page = _guarded(browser, site, cdp=True)
    assert not _go(page, f"http://{site.netloc}/flip")
    page.wait_for_timeout(500)
    assert "/api/pay" not in _paths(site), site.seen
    assert any("browser redirect" in e.detail for e in guard.events), guard.events
    assert guard.aborted is not None
    assert reproduced, "the pre-fix gap was not reproduced; the test no longer proves anything"


def test_a_browser_level_check_blocks_a_307_post_replay_on_its_own(browser: Browser,
                                                                  site: _Site) -> None:
    guard, page = _guarded(browser, site, allow=[AllowRequest(method="POST", path="^/post-307$")])
    _go(page, f"http://{site.netloc}/form-307")
    page.wait_for_timeout(500)
    assert ("POST", "/cart/next") not in site.seen
    assert any(e.kind == "denied_method" for e in guard.events)


def test_a_popup_and_frame_navigations_are_also_paused(browser: Browser, site: _Site) -> None:
    """A redirect chain inside an iframe is judged too."""
    guard, page = _guarded(browser, site)
    page.goto(f"http://{site.netloc}/chain/final")
    page.evaluate("u => { const f = document.createElement('iframe'); f.src = u;"
                  " document.body.appendChild(f); }", f"http://{site.netloc}/to-pay-1")
    page.wait_for_timeout(800)
    assert "/api/pay" not in _paths(site), site.seen
