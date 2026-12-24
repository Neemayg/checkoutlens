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
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from checkoutlens_detect.run import detect_device
from checkoutlens_evidence import build as build_evidence
from checkoutlens_runner.capture import ArtefactStore
from checkoutlens_runner.journey import parse_journey
from checkoutlens_runner.launch import launch_browser, new_context
from checkoutlens_runner.runner import Target, run_device
from checkoutlens_worker.history import patternlab_histories, viewed_skus

EXIT_OK, EXIT_INFRA, EXIT_DENIED = 0, 3, 4
CRASH_MARKERS = ("Target crashed", "has been closed", "TargetClosedError", "Browser closed")


def _watch_parent(ppid: int) -> None:
    while True:
        if os.getppid() != ppid:
            os._exit(EXIT_INFRA)  # the worker died: never keep running unsupervised
        time.sleep(0.5)


ACCOUNT_IDX_OFFSET = 1000   # account-run steps are numbered after the checkout run's


class PrefixedStore(ArtefactStore):
    """The cancellation run's artefacts share the device folder with the checkout run's,
    so their names get a prefix (the step numbers would otherwise collide)."""

    def write(self, kind: str, name: str, data: bytes, contains_trace: bool = False) -> Any:
        return super().write(kind, "acct-" + name, data, contains_trace)


def _status(devices: list[dict[str, Any]]) -> tuple[str, str]:
    statuses = [d["status"] for d in devices]
    if all(s == "succeeded" for s in statuses):
        return "succeeded", ""
    reasons = "; ".join(f"{d['device']}: {d['failure_reason']}" for d in devices
                        if d["failure_reason"])
    if all(s == "failed" for s in statuses):
        return "failed", reasons
    return "partial", reasons


def _browser_fetch(browser: Any) -> Callable[[str], str]:
    def fetch(url: str) -> str:
        ctx = new_context(browser, "desktop_1366")
        try:
            page = ctx.new_page()
            resp = page.goto(url, timeout=10_000)
            if resp is None or not resp.ok:
                raise RuntimeError("history unavailable")
            return str(resp.text())
        finally:
            ctx.close()
    return fetch


def _progress(out: Path, device: str, stage: str) -> None:
    """Tell the worker where the run is. Two fixed names, never page content; losing one is
    harmless, so a failure to write is ignored."""
    tmp = out.with_name("progress.tmp")
    try:
        tmp.write_text(json.dumps({"device": device, "stage": stage}))
        tmp.replace(out.with_name("progress.json"))
    except OSError:
        pass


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
    if fault == "badresult":   # exits OK with a result the database cannot store (REL-07 test)
        args.out.write_text(json.dumps({"status": "succeeded", "devices": [{"device": "x"}]}))
        return EXIT_OK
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
    account_journey = parse_journey(spec["account_journey"]) if spec.get("account_journey") \
        else None
    skus = viewed_skus(journey)
    try:
        with sync_playwright() as p:
            browser = launch_browser(p, spec.get("proxy_server") or None)
            # With a separate browser container this process has no route to PatternLab, so
            # the (PatternLab-only) price history is read through the browser, which goes
            # through the same egress proxy.
            histories = patternlab_histories(
                target.base_url, skus, t["kind"],
                fetch=_browser_fetch(browser) if os.environ.get("CL_BROWSER_WS") else None)
            for device in spec["devices"]:
                store = ArtefactStore(root, spec["run_id"], spec["attempt"], device)
                r = run_device(browser, journey, target, device, store=store,
                               trace=bool(spec.get("trace")),
                               on_stage=lambda st, d=device: _progress(  # type: ignore[misc]
                                   args.out, d, st))
                if r.status == "failed" and any(m in r.failure_reason for m in CRASH_MARKERS):
                    print(f"browser crash on {device}: {r.failure_reason}", file=sys.stderr)
                    return EXIT_INFRA
                dev = json.loads(json.dumps(asdict(r), default=str))
                account_arts: list[dict[str, Any]] = []
                if r.status == "succeeded" and account_journey is not None \
                        and t["kind"] == "patternlab":
                    # Subscription symmetry (PatternLab only): a second, fresh session walks
                    # the cancellation steps and stops before the final cancel action.
                    astore = PrefixedStore(root, spec["run_id"], spec["attempt"], device)
                    _progress(args.out, device, "account")
                    ar = run_device(browser, account_journey, target, device, store=astore)
                    adev = json.loads(json.dumps(asdict(ar), default=str))
                    dev["account_run"] = {"status": ar.status,
                                          "failure_reason": ar.failure_reason}
                    for st in adev["steps"]:
                        st["idx"] += ACCOUNT_IDX_OFFSET
                        dev["steps"].append(st)
                    for ev in adev["guard_events"]:
                        ev["step_idx"] = (ev.get("step_idx") or 0) + ACCOUNT_IDX_OFFSET
                        dev["guard_events"].append(ev)
                    account_arts = astore.manifest()
                # Detectors run only on complete device runs; a partial or failed
                # run has no findings (its coverage is reported instead).
                steps = [{"idx": st["idx"], "op": st["op"], "stage": st["stage"],
                          "url": st["url"], "snapshot": st["snapshot"]} for st in dev["steps"]]
                _progress(args.out, device, "checking")
                found = ([f.to_dict()
                          for f in detect_device(journey, device, steps, histories, t["kind"])]
                         if r.status == "succeeded" else [])
                # Evidence crops come from the stored (already masked) screenshots and
                # are written as artefacts of this attempt, committed with everything
                # else in the run's single transaction.
                build_evidence(found, steps, store, device, t["kind"])
                dev["findings"] = found
                dev["artefacts"] = store.manifest() + account_arts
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
