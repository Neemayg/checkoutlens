"""Seed the local stack with a few PatternLab audits so the dashboard has something to show.

The audits are real runs through the API and the worker (nothing is faked or inserted
by hand), on PatternLab dev scenarios only. No traces are kept.

Usage (stack running, PatternLab target registered):
    CL_ADMIN_TOKEN=... python3 scripts/seed_demo.py [http://127.0.0.1:8080]
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

TIMEOUT_S, TRIES, PAUSE_S = 20.0, 10, 5.0

# One audit per kind of case: each pattern switched on, plus a clean store.
WANT = [("drip_pricing", "on"), ("basket_sneaking", "on"), ("false_urgency", "on"),
        ("confirm_shaming", "on"), ("subscription_trap", "on"), (None, None)]


def call(base: str, token: str, method: str, path: str, body: dict[str, object] | None = None,
         key: str | None = None) -> dict[str, object]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    if not base.startswith(("http://", "https://")):
        raise SystemExit("the API address must start with http:// or https://")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        base + path, data=data, headers=headers, method=method)
    # A small Docker machine can stall for a while when the browser starts. Asking again is safe:
    # reads change nothing, and queueing an audit carries an idempotency key.
    for attempt in range(1, TRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310
                out: dict[str, object] = json.load(r)
                return out
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {e.read()[:200]!r}") from None
        except OSError as e:            # timeouts, refused and dropped connections
            print(f"no answer from the API ({e}); try {attempt} of {TRIES}", flush=True)
            time.sleep(PAUSE_S)
    raise SystemExit("The API stopped answering. Run:  bash scripts/demo.sh check")


def pick(scenarios: list[dict[str, object]], pattern: str | None) -> dict[str, object] | None:
    for s in scenarios:
        pats = s["patterns"]
        if not isinstance(pats, dict):
            continue
        if s["family"] != "base":
            continue
        if pattern is None and not any(v == "on" for v in pats.values()):
            return s
        if pattern is not None and pats.get(pattern) == "on" and \
                sum(v == "on" for v in pats.values()) == 1:
            return s
    return None


def main(argv: list[str]) -> int:
    base = (argv[0] if argv else "http://127.0.0.1:8080").rstrip("/")
    token = os.environ.get("CL_ADMIN_TOKEN", "")
    if len(token) < 32:
        print("set CL_ADMIN_TOKEN (the same one the API was started with)", file=sys.stderr)
        return 2
    listed = call(base, token, "GET", "/v1/patternlab/scenarios")["scenarios"]
    if not isinstance(listed, list):
        raise SystemExit("unexpected scenario list from the API")
    ids: list[tuple[str, str]] = []
    for pattern, _ in WANT:
        s = pick(listed, pattern)
        if s is None:
            print(f"no base scenario for {pattern or 'a clean store'}; skipped")
            continue
        body: dict[str, object] = {"target_id": "tgt_patternlab", "scenario_id": s["id"]}
        out = call(base, token, "POST", "/v1/audits", body, key=f"demo-{s['id']}")
        # The same key returns the earlier audit. If that one did not finish, run a new one.
        before = call(base, token, "GET", f"/v1/audits/{out['audit_id']}").get("status")
        if before in ("failed", "partial"):
            out = call(base, token, "POST", "/v1/audits", body,
                       key=f"demo-{s['id']}-{int(time.time())}")
        ids.append((str(out["audit_id"]), str(s["name"])))
        print(f"queued {s['name']}")
    pending = dict(ids)
    unfinished: list[str] = []
    deadline = time.time() + 1800
    while pending and time.time() < deadline:
        for aid in list(pending):
            st = call(base, token, "GET", f"/v1/audits/{aid}").get("status")
            if st in ("succeeded", "failed", "partial"):
                name = pending.pop(aid)
                print(f"{st:10} {name}", flush=True)
                if st != "succeeded":
                    unfinished.append(name)
        if pending:
            time.sleep(4)
    if pending:
        print(f"still running: {', '.join(pending.values())}")
        return 1
    if unfinished:
        print(f"did not finish: {', '.join(unfinished)}. Run:  bash scripts/demo.sh check")
        return 1
    print(f"done. open {base}/ui/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
