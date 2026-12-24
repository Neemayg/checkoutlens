"""Run INSIDE the browser container: is Chromium's sandbox really in force? (review SEC-03)

Looks at the processes, not only the setting. A sandboxed zygote lives in its own process-ID
namespace (two or more entries in NSpid), and no process may carry --no-sandbox. Then a page is
opened in a second Chromium in the same container: its renderer must be in its own namespace AND
have more seccomp filters than the container gave it.
"""

import glob
import os

from playwright.sync_api import sync_playwright

Proc = tuple[str, dict[str, str]]


def status(path: str) -> dict[str, str]:
    with open(path, encoding="utf-8") as f:
        pairs = [line.rstrip("\n").split(":\t", 1) for line in f if ":\t" in line]
    return {k: v for k, v in pairs}


def chromium() -> dict[int, Proc]:
    out: dict[int, Proc] = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            with open(d + "/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode()
            st = status(d + "/status")
        except OSError:
            continue            # the process ended while we were looking
        if "chrom" in cmd or "headless_shell" in cmd:
            out[int(os.path.basename(d))] = (cmd, st)
    return out


def need(ok: object, why: object) -> None:
    if not ok:
        raise SystemExit(f"sandbox check failed: {why}")


def main() -> None:
    served = chromium()
    need(served, "no Chromium process found")
    need(not [c for c, _ in served.values() if " --no-sandbox" in c], "--no-sandbox in use")
    zygotes = [st for c, st in served.values()
               if "--type=zygote" in c and "--no-zygote-sandbox" not in c]
    need(zygotes, "no sandboxed zygote")
    need(all(len(st["NSpid"].split()) >= 2 for st in zygotes), "zygote has no own namespace")
    own = int(status("/proc/self/status")["Seccomp_filters"])
    with sync_playwright() as p:
        b = p.chromium.launch(chromium_sandbox=True)
        b.new_page().set_content("<p>ok</p>")
        renderers = [st for pid, (c, st) in chromium().items()
                     if pid not in served and "--type=renderer" in c]
        need(renderers, "no renderer found")
        for st in renderers:
            need(len(st["NSpid"].split()) >= 2, "renderer shares the container's namespace")
            need(int(st["Seccomp_filters"]) > own, "renderer has no seccomp filter of its own")
        b.close()
    print("sandboxed zygotes:", len(zygotes), "renderers checked:", len(renderers))


main()
