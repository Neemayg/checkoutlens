"""The demo seeding script waits for a stalled API instead of crashing."""

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import seed_demo


def test_call_retries_after_a_stall(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    done = threading.Event()

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            if len(seen) == 1:
                done.wait(0.6)          # longer than the client waits
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status": "succeeded"}')

        def log_message(self, *a: object) -> None: ...

    srv = HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(seed_demo, "TIMEOUT_S", 0.2)
    monkeypatch.setattr(seed_demo, "PAUSE_S", 0.01)
    try:
        out = seed_demo.call(f"http://127.0.0.1:{srv.server_port}", "t", "GET", "/x")
    finally:
        done.set()
        srv.shutdown()
        srv.server_close()
    assert out == {"status": "succeeded"} and len(seen) >= 2


def test_call_gives_up_with_a_plain_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seed_demo, "TRIES", 2)
    monkeypatch.setattr(seed_demo, "PAUSE_S", 0)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(SystemExit, match="demo.sh check"):
        seed_demo.call(f"http://127.0.0.1:{port}", "t", "GET", "/x")
