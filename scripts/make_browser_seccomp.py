#!/usr/bin/env python3
"""Build docker/browser/seccomp_profile.json from Playwright's published profile.

Source: github.com/microsoft/playwright, tag v1.64.1 (commit cfe490d9), utils/docker/
seccomp_profile.json, kept unmodified (Apache-2.0) beside the result. Two changes, nothing else:

1. `chroot` is allowed. The published rule needs CAP_SYS_CHROOT on the container, which ours
   drops. Chromium's sandbox calls it inside its own user namespace. The kernel still refuses
   it to any process without that capability in its namespace.
2. `io_uring_*` is removed. Docker's current default profile blocks it; this older one does not.

`--check` fails if the committed file differs from what this script builds.
"""

import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1] / "docker" / "browser"
SOURCE = HERE / "seccomp_playwright_v1.64.1.json"
RESULT = HERE / "seccomp_profile.json"
SOURCE_SHA256 = "cc3e61cabda6bbc1e53e54d27ba4d55a9d3be829b6dd1a596f4a7b31b1cc7849"
IO_URING = {"io_uring_enter", "io_uring_register", "io_uring_setup"}


def build(source: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(source)
    for rule in out["syscalls"]:
        rule["names"] = [n for n in rule["names"] if n not in IO_URING]
    out["syscalls"].insert(1, {
        "comment": "CheckoutLens: Chromium's sandbox calls chroot inside its user namespace",
        "names": ["chroot"], "action": "SCMP_ACT_ALLOW", "args": [], "includes": {},
        "excludes": {}})
    return out


def main(argv: list[str]) -> int:
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        print("the published profile was modified", file=sys.stderr)
        return 1
    text = json.dumps(build(json.loads(raw)), indent=2) + "\n"
    if "--check" in argv:
        ok = RESULT.exists() and RESULT.read_text(encoding="utf-8") == text
        print("seccomp profile: ok" if ok else "seccomp profile differs from its source")
        return 0 if ok else 1
    RESULT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
