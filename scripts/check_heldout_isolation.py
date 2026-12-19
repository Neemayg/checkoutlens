#!/usr/bin/env python3
"""T2.5 guard: detector code and detector tests must never reach held-out data.

Fails if any Python file outside the allowlist mentions the held-out switch,
the held-out list, a held-out scenario id or name, or reads the scenario set
files directly instead of through patternlab.scenarios.load_scenarios(), which
refuses held-out scenarios unless CHECKOUTLENS_ALLOW_HELDOUT=1.

Allowed: PatternLab itself (it serves every scenario), the set generator, the
ground-truth tests, this guard, and the future evaluation harness under eval/.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = (
    "patternlab/patternlab/",
    "patternlab/tests/test_g2_",
    "scripts/gen_scenarios.py",
    "scripts/check_heldout_isolation.py",
    "tests/test_heldout_guard.py",
    "eval/",
)
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache",
             ".ruff_cache", ".pytest_cache"}


def needles() -> list[str]:
    out = ["CHECKOUTLENS_ALLOW_HELDOUT", "ALLOW_HELDOUT_ENV", "include_heldout",
           "HELDOUT.json", "HELDOUT_FILE", "HELDOUT_B", "scenarios/pl-v1.1", "SET_DIR",
           "serve_scenarios", "_all_scenarios", "manifest_for", "heldout_families"]
    set_dir = ROOT / "patternlab" / "scenarios" / "pl-v1.1"
    index = json.loads((set_dir / "index.json").read_text(encoding="utf-8"))
    for s in index["scenarios"]:
        if s["split"] == "heldout":
            out += [s["id"], s["name"]]
    return out


def violations() -> list[str]:
    found = []
    words = needles()
    for path in ROOT.rglob("*"):
        # Every text file, not only Python: compose files, Dockerfiles, shell scripts and CI
        # must not set the switch or name a held-out scenario either (change F). Documentation
        # may describe the switch; the scenario files themselves are PatternLab's own data.
        if not path.is_file() or SKIP_DIRS & set(path.parts):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(ALLOWED) or rel.startswith(("docs/", "claude/", "patternlab/scenarios/")):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue     # binary file
        found += [f"{rel}: {w}" for w in words if w in text]
    return found


if __name__ == "__main__":
    bad = violations()
    for line in bad:
        print("held-out leak:", line)
    print("held-out isolation:", "FAIL" if bad else "ok")
    sys.exit(1 if bad else 0)
