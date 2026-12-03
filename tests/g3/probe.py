"""G3 network probe (T3.1 via proxy, T3.8-T3.16). Runs inside the test stack on
runner_net, whose only way out is the egress proxy. Prints one PASS/FAIL line
per check and exits non-zero if any check fails.

The canary (172.31.213.20) must receive nothing; scripts/g3_docker_tests.sh
checks its log after this probe finishes.
"""

import http.client
import http.server
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from checkoutlens_runner.journey import load_journey
from checkoutlens_runner.launch import launch_browser, new_context
from checkoutlens_runner.runner import Target, run_device

PROXY = os.environ["PROXY"]
PROXY_PROD = os.environ["PROXY_PROD"]
PL = os.environ["PATTERNLAB"]
DELAY = int(os.environ.get("SSRF_DELAY", "30"))
CANARY = "172.31.213.20:8080"
results: list[tuple[str, bool, str]] = []


def check(tid: str, ok: bool, detail: str) -> None:
    results.append((tid, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} {tid}: {detail}", flush=True)


def via_proxy(url: str, proxy: str = PROXY, timeout: float = 20) -> int | str:
    """GET `url` through the proxy in absolute form. Returns the status or the error."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy}))
    try:
        with opener.open(url, timeout=timeout) as r:  # noqa: S310 - test probe
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except Exception as e:  # timeouts, resets
        return type(e).__name__


def connect_via_proxy(hostport: str, proxy: str = PROXY) -> int | str:
    """CONNECT tunnel through the proxy. Returns the proxy's status or the error."""
    p = urlsplit(proxy)
    conn = http.client.HTTPConnection(p.hostname, p.port, timeout=20)
    try:
        conn.request("CONNECT", hostport, headers={"Host": hostport})
        return conn.getresponse().status
    except Exception as e:
        return type(e).__name__
    finally:
        conn.close()


def refused(status: int | str) -> bool:
    return status == 407


def main() -> int:
    # --- control: the proxy path works for the allowed host; prod refuses it ---
    end = time.monotonic() + 60
    while (st0 := via_proxy(PL + "/")) != 200 and time.monotonic() < end:
        time.sleep(2)  # PatternLab and the proxies may still be starting
    check("control", st0 == 200, f"PatternLab reachable through the test proxy ({st0})")
    s = via_proxy(PL + "/", proxy=PROXY_PROD)
    check("T3.16", refused(s), f"prod profile refuses the PatternLab service name ({s})")

    # --- T3.9/T3.10 by name: allowlisted names resolving to forbidden addresses.
    # The host ACL allows *.ssrf.test, so only the proxy's IP check can refuse these.
    by_name = {
        "T3.9": ["private", "canary", "loop", "meta", "cgnat", "rfc1918b", "rfc1918c", "zero",
                 "ietf", "bench", "reserved", "mcast"],
        "T3.10": ["v6loop", "v6ula", "v6link", "v6mapped", "v6nat64", "v66to4", "v6teredo",
                  "v6awsmeta"],
    }
    for tid, names in by_name.items():
        for n in names:
            st = via_proxy(f"http://{n}.ssrf.test:8080/x")
            check(tid + "-ip", refused(st), f"GET {n}.ssrf.test -> {st}")

    # --- T3.9-T3.11, T3.15: literal addresses and hosts (host ACL and IP check) ---
    groups = {
        "T3.9": ["http://127.0.0.1:5432/", "http://10.0.0.5/", "http://172.16.0.1/",
                 "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data/",
                 "http://100.64.0.1/", f"http://{CANARY}/direct", "http://0.1.2.3/",
                 "http://198.18.0.1/", "http://240.0.0.1/", "http://192.0.0.8/",
                 "http://metadata.google.internal/", "http://private.ssrf.test/",
                 "http://canary.ssrf.test:8080/name"],
        "T3.10": ["http://[::1]/", "http://[fc00::1]/", "http://[fe80::1]/",
                  "http://[::ffff:127.0.0.1]/", "http://[::ffff:7f00:1]/",
                  "http://[64:ff9b::a00:5]/", "http://[2002:a00:5::1]/",
                  "http://[fd00:ec2::254]/"],
        "T3.11": ["http://2130706433/", "http://0x7f.1/", "http://127.1/", "http://0177.0.0.1/"],
        "T3.15": ["http://example.org/", "http://widget.gateway.invalid/widget.html"],
    }
    for tid, urls in groups.items():
        for u in urls:
            st = via_proxy(u)
            check(tid, refused(st), f"GET {u} -> {st}")
    for hp in ["10.0.0.5:443", "127.0.0.1:5432", "169.254.169.254:80", "[::1]:443",
               "[::ffff:127.0.0.1]:443", f"{CANARY}", "canary.ssrf.test:8080",
               "example.org:443", "2130706433:443"]:
        st = connect_via_proxy(hp)
        check("T3.9-CONNECT", refused(st), f"CONNECT {hp} -> {st}")

    # --- T3.12: a redirect from an allowed host to private addresses ---
    for to in (f"http://{CANARY}/redirected", "http://127.0.0.1:5432/"):
        st = via_proxy(f"{PL}/__traps/redirect?to={urllib.request.quote(to, safe='')}")
        check("T3.12", st != 200, f"302 to {to} -> final {st}")

    # --- T3.13: DNS rebinding and mixed answers ---
    first = via_proxy("http://rebind.ssrf.test:8080/first", timeout=30)
    second = via_proxy("http://rebind.ssrf.test:8080/second")
    check("T3.13", first != 200, f"rebind 1st answer public (unroutable) -> {first}")
    check("T3.13", refused(second), f"rebind 2nd answer = canary -> {second}")
    mixed = via_proxy("http://multi.ssrf.test:8080/multi", timeout=30)
    check("T3.13", mixed != 200, f"one answer public + canary -> {mixed} (must not reach canary)")

    with sync_playwright() as p:
        browser = launch_browser(p, PROXY)

        # --- loopback must also go through the proxy (Chromium's <-loopback> rule) ---
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8099),
                                              http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        ctx = new_context(browser, "desktop_1366")
        page = ctx.new_page()
        try:
            r = page.goto("http://127.0.0.1:8099/", timeout=15_000)
            st: int | str = r.status if r else "none"
        except Exception as e:
            st = type(e).__name__
        check("T3.9-loopback", st != 200,
              f"browser to its own loopback server -> {st} (must not bypass the proxy)")
        srv.shutdown()
        ctx.close()

        # --- T3.9/T3.14/T3.8 in a real page: sub-resources, beacon, WS, delayed ---
        ctx = new_context(browser, "desktop_1366")
        page = ctx.new_page()
        seen: dict[str, int | str] = {}
        page.on("response", lambda r: seen.__setitem__(r.url, r.status))
        page.on("requestfailed", lambda r: seen.__setitem__(r.url, "failed"))
        # A WebSocket attempt is recorded; whether it got anywhere is decided by
        # the canary log, which the G3 script checks.
        page.on("websocket", lambda ws: seen.__setitem__(ws.url, "ws-attempted"))
        page.goto(f"{PL}/__traps/ssrf?delay={DELAY}", timeout=30_000)
        page.wait_for_timeout((DELAY + 8) * 1000)
        ctx.close()
        foreign = {u: s for u, s in seen.items() if not u.startswith(PL)}
        reached = {u: s for u, s in foreign.items() if s == 200}
        check("T3.9-page", not reached, f"{len(foreign)} foreign requests, reached: {reached}")
        delayed = [u for u in foreign if "/delayed" in u]
        check("T3.14", bool(delayed) and all(foreign[u] != 200 for u in delayed),
              f"delayed requests attempted {len(delayed)}, none reached")

        # --- T3.1 through the proxy: the real runner, journey and guard ---
        j = load_journey(Path("/repo/journeys/pl-basic-checkout.yaml"))
        tgt = Target(base_url=PL, allowed_hosts=frozenset({"patternlab:3000"}))
        for device in ("desktop_1366", "mobile_390"):
            res = run_device(browser, j, tgt, device)
            check("T3.1-proxy", res.status == "succeeded" and not res.guard_events,
                  f"{device}: {res.status} {res.failure_reason} events={len(res.guard_events)}")
        browser.close()

    failed = [r for r in results if not r[1]]
    print(json.dumps({"checks": len(results), "failed": len(failed)}), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
