#!/usr/bin/env python3
"""Backup retention: keep the newest backup of each of the last N days, ISO weeks and months.

    python3 scripts/backup_retention.py backups            # dry run: prints what it would delete
    python3 scripts/backup_retention.py backups --apply    # deletes (and the matching .sha256)

Defaults: 7 daily, 4 weekly, 6 monthly. The newest backup is always kept, and nothing is
deleted if the directory holds a file whose name this script does not recognise.
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

NAME = re.compile(r"^cl-backup-(\d{8}T\d{6}Z)\.tar\.gpg$")


def stamp(name: str) -> datetime | None:
    m = NAME.match(name)
    return datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ") if m else None


def plan(
    names: list[str], daily: int = 7, weekly: int = 4, monthly: int = 6
) -> tuple[set[str], set[str]]:
    dated = sorted(((stamp(n), n) for n in names if stamp(n)), reverse=True)   # newest first
    keep: set[str] = set()
    if dated:
        keep.add(dated[0][1])
    for key, limit in ((lambda d: d.date(), daily),
                       (lambda d: d.isocalendar()[:2], weekly),
                       (lambda d: (d.year, d.month), monthly)):
        seen: list[object] = []
        for d, n in dated:                                   # newest of each period wins
            k = key(d)  # type: ignore[no-untyped-call]
            if k not in seen:
                seen.append(k)
                if len(seen) <= limit:
                    keep.add(n)
    return keep, {n for _, n in dated} - keep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("--daily", type=int, default=7)
    ap.add_argument("--weekly", type=int, default=4)
    ap.add_argument("--monthly", type=int, default=6)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    files = sorted(p.name for p in a.dir.iterdir() if p.is_file())
    unknown = [n for n in files if not stamp(n) and not n.endswith(".sha256")]
    if unknown:
        print(f"refusing: unrecognised file(s) in {a.dir}: {unknown}", file=sys.stderr)
        return 2
    keep, drop = plan(files, a.daily, a.weekly, a.monthly)
    for n in sorted(drop):
        print(("delete " if a.apply else "would delete ") + n)
        if a.apply:
            (a.dir / n).unlink()
            (a.dir / (n + ".sha256")).unlink(missing_ok=True)
    print(f"keeping {len(keep)}, {'deleted' if a.apply else 'would delete'} {len(drop)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
