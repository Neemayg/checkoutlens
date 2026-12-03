"""Browser and context settings (roadmap Phase 3, task 3).

- All traffic goes through the egress proxy when one is given. `<-loopback>`
  removes Chromium's built-in rule that sends localhost and 127.0.0.1 direct,
  so even loopback goes through the proxy (which refuses it).
- QUIC is off and WebRTC may not use non-proxied UDP, so neither can bypass the proxy.
- Service workers are blocked so the route guard sees every request; downloads are refused.
- Indian locale and timezone, fixed for reproducible evidence.
"""

from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright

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


def launch_browser(p: Playwright, proxy_server: str | None) -> Browser:
    kwargs: dict[str, Any] = {"args": list(CHROMIUM_ARGS)}
    if proxy_server:
        kwargs["proxy"] = {"server": proxy_server, "bypass": "<-loopback>"}
    return p.chromium.launch(**kwargs)


def new_context(browser: Browser, device: str) -> BrowserContext:
    return browser.new_context(
        locale="en-IN", timezone_id="Asia/Kolkata",
        service_workers="block", accept_downloads=False,
        **DEVICES[device])
