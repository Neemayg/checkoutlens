"""Run one attempt of a run in a child process and write its result as JSON.

The worker kills this process on the run timeout or a lost lease, so one stuck
browser can't outlive its lease. It also exits by itself if the worker dies.

Exit codes: 0 result written · 3 infrastructure error (retryable) ·
4 access denied by policy (never retried).
"""

import argparse
import json
import os
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from checkoutlens_detect.run import detect_device
from checkoutlens_evidence import build as build_evidence
from checkoutlens_runner.capture import ArtefactStore
from checkoutlens_runner.journey import parse_journey
from checkoutlens_runner.launch import launch_browser
from checkoutlens_runner.runner import Target, run_device

EXIT_OK, EXIT_INFRA, EXIT_DENIED = 0, 3, 4
CRASH_MARKERS = ("Target crashed", "has been closed", "TargetClosedError", "Browser closed")


def _watch_parent(ppid: int) -> None:
    while True:
        if os.getppid() != ppid:
            os._exit(EXIT_INFRA)  # the worker died: never keep running unsupervised
        time.sleep(0.5)


def _status(devices: list[dict[str, Any]]) -> tuple[str, str]:
    statuses = [d["status"] for d in devices]
    if all(s == "succeeded" for s in statuses):
        return "succeeded", ""
    reasons = "; ".join(f"{d['device']}: {d['failure_reason']}" for d in devices
                        if d["failure_reason"])
    if all(s == "failed" for s in statuses):
        return "failed", reasons
    return "partial", reasons


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    threading.Thread(target=_watch_parent, args=(os.getppid(),), daemon=True).start()
    spec = json.loads(args.spec.read_text())

    fault = os.environ.get("CL_TEST_FAULT", "") if spec.get("profile") == "test" else ""
    if fault == "crash":
        print("simulated browser crash (test profile)", file=sys.stderr)
        return EXIT_INFRA
    if fault == "hang":
        time.sleep(3600)
    if fault.startswith("slow:"):
        time.sleep(float(fault.split(":", 1)[1]))

    t = spec["target"]
    if not t["enabled"] or t["kind"] == "third_party_public":
        print("access_denied: target not enabled for automated runs", file=sys.stderr)
        return EXIT_DENIED
    target = Target(base_url=t["base_url"].rstrip("/"), allowed_hosts=frozenset(t["allowed_hosts"]),
                    kind=t["kind"], capture_patterns=tuple(t["capture_patterns"]))
    journey = parse_journey(spec["journey"])
    root = Path(spec["artefact_root"])
    devices: list[dict[str, Any]] = []
    try:
        with sync_playwright() as p:
            browser = launch_browser(p, spec.get("proxy_server") or None)
            for device in spec["devices"]:
                store = ArtefactStore(root, spec["run_id"], spec["attempt"], device)
                r = run_device(browser, journey, target, device, store=store,
                               trace=bool(spec.get("trace")))
                if r.status == "failed" and any(m in r.failure_reason for m in CRASH_MARKERS):
                    print(f"browser crash on {device}: {r.failure_reason}", file=sys.stderr)
                    return EXIT_INFRA
                dev = json.loads(json.dumps(asdict(r), default=str))
                # Detectors run only on complete device runs; a partial or failed
                # run has no findings (its coverage is reported instead).
                steps = [{"idx": st.idx, "op": st.op, "stage": st.stage, "url": st.url,
                          "snapshot": st.snapshot} for st in r.steps]
                found = ([f.to_dict() for f in detect_device(journey, device, steps)]
                         if r.status == "succeeded" else [])
                # Evidence crops come from the stored (already masked) screenshots and
                # are written as artefacts of this attempt, committed with everything
                # else in the run's single transaction.
                build_evidence(found, steps, store, device, t["kind"])
                dev["findings"] = found
                dev["artefacts"] = store.manifest()
                devices.append(json.loads(json.dumps(dev, default=str)))
            browser.close()
    except PlaywrightError as e:
        print(f"infrastructure error: {e}", file=sys.stderr)
        return EXIT_INFRA
    status, reason = _status(devices)
    args.out.write_text(json.dumps({"status": status, "failure_reason": reason,
                                    "devices": devices}))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
