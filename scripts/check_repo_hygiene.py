#!/usr/bin/env python3
"""Fail if files that are about to be committed contain secrets, browser data,
traces, cookies or personal data. Runs in CI and as a pre-commit hook.

Usage:
  check_repo_hygiene.py            scan files tracked or staged in git (CI)
  check_repo_hygiene.py PATH ...   scan the given files/directories (tests)

Complements gitleaks (CI) with project-specific rules. Exit code 1 on findings.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

# File names/paths that must never be committed.
FORBIDDEN_PATH_PATTERNS = [
    r"(^|/)\.env($|\.(?!example$)[^/]+$)",
    r"\.(pem|key|p12|pfx|har|sqlite3?|db|dump)$",
    r"(^|/)trace[^/]*\.zip$",
    r"(^|/)storage_state[^/]*\.json$",
    r"cookies?[^/]*\.(json|txt)$",
    r"(^|/)(artefacts|artifacts|traces|screenshots|test-results|pgdata|browser-profile)/",
    r"(^|/)id_rsa",
]

# Content patterns (applied to text files).
SECRET_CONTENT_PATTERNS = {
    "private key block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "AWS access key id": r"\bAKIA[0-9A-Z]{16}\b",
    "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}\b",
    "GitHub token": r"\bgh[pousr]_[0-9A-Za-z]{36,}\b",
    "Slack token": r"\bxox[abpors]-[0-9A-Za-z-]{10,}\b",
    "bearer token": r"(?i)authorization:\s*bearer\s+[0-9a-z._\-]{16,}",
    "Set-Cookie header": r"(?im)^\s*set-cookie\s*:",
    "Cookie header": r"(?im)^\s*cookie\s*:\s*\S+=",
    "Postgres URL with password": r"postgres(?:ql)?://[^:\s/]+:[^@\s]{3,}@",
    "Indian mobile number": r"(?<![\d+])(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)",
    "Aadhaar-like number": r"(?<!\d)[2-9]\d{3}\s\d{4}\s\d{4}(?!\d)",
    "Playwright trace marker": r'"type"\s*:\s*"context-options"',
}

# Files allowed to *mention* patterns (this scanner and its own tests).
SELF_EXEMPT = {"scripts/check_repo_hygiene.py"}
TEXT_LIMIT = 2_000_000  # bytes; larger files are flagged for manual review


def _git_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def _expand(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        files.extend(sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else [p])
    return files


def scan(files: list[Path], root: Path) -> list[str]:
    problems: list[str] = []
    for f in files:
        try:
            rel = f.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            rel = f.as_posix()
        if rel in SELF_EXEMPT:
            continue
        for pat in FORBIDDEN_PATH_PATTERNS:
            if re.search(pat, rel):
                problems.append(f"{rel}: forbidden file type/location ({pat})")
                break
        try:
            size = f.stat().st_size
        except OSError:
            continue
        if size > TEXT_LIMIT:
            problems.append(f"{rel}: file larger than {TEXT_LIMIT} bytes, review manually")
            continue
        try:
            text = f.read_text(encoding="utf-8")
            if f.suffix == ".lock":
                # Package hashes contain runs of digits. Only exact pip hashes are left out;
                # everything else in the file is still scanned.
                text = re.sub(r"--hash=sha256:[0-9a-f]{64}(?![0-9a-f])", "", text)
        except (UnicodeDecodeError, OSError):
            continue  # binary; path rules above still apply
        for name, pat in SECRET_CONTENT_PATTERNS.items():
            if re.search(pat, text):
                problems.append(f"{rel}: possible {name}")
    return problems


def main(argv: list[str]) -> int:
    root = Path.cwd()
    files = _expand(argv) if argv else [root / p for p in _git_files(root)]
    problems = scan(files, root)
    for p in problems:
        print(f"HYGIENE: {p}")
    print(f"hygiene scan: {len(files)} files, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
