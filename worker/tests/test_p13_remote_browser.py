"""The isolated browser container's server, driven the way the worker drives it.

Starts docker/browser/serve.js (Playwright's own Node, from the installed driver) with a
small forwarding proxy standing in for Smokescreen, then drives it from a separate Python
process through `launch_browser` with CL_BROWSER_WS set, exactly as `execute.py` does.
"""

import http.server
import json
import os
import socket
import subprocess
import sys
import textwrap
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import playwright
import pytest

REPO = Path(__file__).resolve().parents[2]
DRIVER = Path(playwright.__file__).parent / "driver"
TOKEN = "t" * 40


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _Proxy(http.server.BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        type(self).seen.append(self.path)
        try:
            with urllib.request.urlopen(self.path, timeout=10) as r:  # noqa: S310
                body = r.read()
                self.send_response(r.status)
                self.send_header("Content-Type", r.headers.get("Content-Type", "text/html"))
        except Exception:
            self.send_response(502)
            body = b""
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a: object) -> None:
        pass


@pytest.fixture()
def proxy() -> Iterator[tuple[str, list[str]]]:
    _Proxy.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Proxy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", _Proxy.seen
    srv.shutdown()


def _start_server(proxy_url: str, port: int, token: str = TOKEN) -> subprocess.Popen[str]:
    env = {**os.environ, "PW_PKG": str(DRIVER / "package"), "CL_BROWSER_TOKEN": token,
           "CL_PROXY_SERVER": proxy_url, "CL_BROWSER_PORT": str(port)}
    proc = subprocess.Popen([str(DRIVER / "node"), str(REPO / "docker/browser/serve.js")],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return proc
        time.sleep(0.2)
    proc.kill()
    raise RuntimeError("browser server did not start")


DRIVE = textwrap.dedent("""
    import json, sys
    from playwright.sync_api import sync_playwright
    from checkoutlens_runner.launch import launch_browser, new_context
    with sync_playwright() as p:
        b = launch_browser(p, None)
        ctx = new_context(b, "desktop_1366")
        page = ctx.new_page()
        page.goto(sys.argv[1], timeout=15000)
        print(json.dumps({"title": page.title(), "ua": page.evaluate("navigator.userAgent")}))
        b.close()
""")


def _drive(url: str, ws: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CL_BROWSER_WS": ws,
           "PYTHONPATH": f"{REPO}/worker:{REPO}/patternlab"}
    return subprocess.run([sys.executable, "-c", DRIVE, url], env=env, text=True,
                          capture_output=True, timeout=90)


def test_worker_drives_the_remote_browser_and_traffic_uses_the_proxy(
        proxy: tuple[str, list[str]], patternlab_url: str) -> None:
    url, seen = proxy
    port = _free_port()
    srv = _start_server(url, port)
    try:
        r = _drive(f"{patternlab_url}/", f"ws://127.0.0.1:{port}/{TOKEN}")
        assert r.returncode == 0, r.stderr[-400:]
        assert json.loads(r.stdout)["title"]
        # Loopback is not exempt: the page load went through the proxy, not directly.
        assert any(patternlab_url in p for p in seen), seen
    finally:
        srv.kill()


def test_control_endpoint_needs_the_secret_path(proxy: tuple[str, list[str]],
                                                patternlab_url: str) -> None:
    port = _free_port()
    srv = _start_server(proxy[0], port)
    try:
        env = {**os.environ, "CL_BROWSER_WS": f"ws://127.0.0.1:{port}/wrong-path-" + "x" * 30,
               "PYTHONPATH": f"{REPO}/worker:{REPO}/patternlab"}
        code = ("import checkoutlens_runner.launch as l\n"
                "l.CONNECT_ATTEMPTS, l.CONNECT_WAIT_S = 1, 0.1\n" + DRIVE)
        r = subprocess.run([sys.executable, "-c", code, f"{patternlab_url}/"], env=env,
                           text=True, capture_output=True, timeout=90)
        assert r.returncode != 0
        # The failure text must not echo the endpoint (its path is the credential).
        assert "wrong-path" not in r.stderr and TOKEN not in r.stderr
    finally:
        srv.kill()


def test_server_refuses_to_start_without_token_or_proxy() -> None:
    base = {**os.environ, "PW_PKG": str(DRIVER / "package")}
    for env in ({**base, "CL_BROWSER_TOKEN": "short", "CL_PROXY_SERVER": "http://p:1"},
                {**base, "CL_BROWSER_TOKEN": TOKEN, "CL_PROXY_SERVER": ""}):
        r = subprocess.run([str(DRIVER / "node"), str(REPO / "docker/browser/serve.js")],
                           env=env, capture_output=True, text=True, timeout=30)
        assert r.returncode == 2
