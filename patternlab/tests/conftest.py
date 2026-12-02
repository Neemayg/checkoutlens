"""Shared fixtures: run PatternLab in-process on a free port, per profile."""

import socket
import threading
import time
from collections.abc import Callable, Iterator

import pytest
import uvicorn

from patternlab.app import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def serve() -> Iterator[Callable[..., str]]:
    """serve(profile="test", gst_mode="inclusive") -> base URL."""
    servers: list[tuple[uvicorn.Server, threading.Thread]] = []

    def start(profile: str = "test", gst_mode: str = "inclusive") -> str:
        port = _free_port()
        config = uvicorn.Config(create_app(profile, gst_mode), host="127.0.0.1",
                                port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("PatternLab did not start")
            time.sleep(0.02)
        servers.append((server, thread))
        return f"http://127.0.0.1:{port}"

    yield start
    for server, thread in servers:
        server.should_exit = True
        thread.join(timeout=5)
