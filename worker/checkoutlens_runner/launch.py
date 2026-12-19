"""Browser and context settings (roadmap Phase 3, task 3).

- All traffic goes through the egress proxy when one is given. `<-loopback>`
  removes Chromium's built-in rule that sends localhost and 127.0.0.1 direct,
  so even loopback goes through the proxy (which refuses it).
- QUIC is off and WebRTC may not use non-proxied UDP, so neither can bypass the proxy.
- Service workers are blocked so the route guard sees every request; downloads are refused.
- With CL_BROWSER_WS set, Chromium runs in a separate container (no database access) and this
  process only drives it over a private, path-authenticated WebSocket.
- Indian locale and timezone, fixed for reproducible evidence.
"""

import os
import time
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright
from playwright.sync_api import Error as PlaywrightError

CHROMIUM_ARGS: tuple[str, ...] = (
    "--disable-quic",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--no-pings",
    "--disable-sync",
)

DEVICES: dict[str, dict[str, Any]] = {
    "desktop_1366": {"viewport": {"width": 1366, "height": 800}},
    "mobile_390": {"viewport": {"width": 390, "height": 844}, "is_mobile": True,
                   "has_touch": True, "device_scale_factor": 3},
}


CONNECT_ATTEMPTS = 15
CONNECT_WAIT_S = 2.0


def connect_browser(p: Playwright, ws_endpoint: str) -> Browser:
    """Attach to the isolated browser container's Playwright server.

    The server launches Chromium with the proxy and flags as defaults. A client with the token
    could still request a different proxy per context or use raw CDP, so this is not a lock;
    the enforced boundary is the browser container's network (review finding SEC-08).
    If the container is restarting (it crashed, or is starting up), wait for it for about
    30 s. Errors from here never print the endpoint: its path is the control credential.
    """
    last: Exception | None = None
    for _ in range(CONNECT_ATTEMPTS):
        try:
            return p.chromium.connect(ws_endpoint, timeout=5000)
        except PlaywrightError as e:
            last = e
            time.sleep(CONNECT_WAIT_S)
    raise PlaywrightError(
        f"browser container unreachable ({type(last).__name__})") from None


def launch_browser(p: Playwright, proxy_server: str | None) -> Browser:
    ws = os.environ.get("CL_BROWSER_WS", "")
    if ws:
        return connect_browser(p, ws)
    kwargs: dict[str, Any] = {"args": list(CHROMIUM_ARGS)}
    if proxy_server:
        kwargs["proxy"] = {"server": proxy_server, "bypass": "<-loopback>"}
    return p.chromium.launch(**kwargs)


def new_context(browser: Browser, device: str) -> BrowserContext:
    return browser.new_context(
        locale="en-IN", timezone_id="Asia/Kolkata",
        service_workers="block", accept_downloads=False,
        **DEVICES[device])
