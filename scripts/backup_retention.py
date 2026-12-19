#!/usr/bin/env python3
"""Backup retention: keep the newest backup of each of the last N days, ISO weeks and months.

    python3 scripts/backup_retention.py backups            # dry run: prints what it would delete
    python3 scripts/backup_retention.py backups --apply    # deletes (and the matching .sha256)

Defaults: 7 daily, 4 weekly, 6 monthly. Only verified backups (a matching .sha256 next to them)
count; an unverified file is never kept in place of a verified one and is reported, not deleted.
Nothing is deleted if the directory holds a file whose name this script does not recognise, or if
the newest backup is unverified (fix that first).
"""

import argparse
import hashlib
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


def verified(d: Path, name: str) -> bool:
    side = d / (name + ".sha256")
    if not side.is_file():
        return False
    want = side.read_text().split()[0] if side.read_text().split() else ""
    h = hashlib.sha256()
    with open(d / name, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == want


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
    backups = [n for n in files if stamp(n)]
    good = [n for n in backups if verified(a.dir, n)]
    bad = sorted(set(backups) - set(good))
    for n in bad:
        print(f"unverified (no or wrong .sha256), left alone: {n}", file=sys.stderr)
    if backups and max(backups) in bad:
        print("refusing: the newest backup is unverified; check the backup job first",
              file=sys.stderr)
        return 3
    keep, drop = plan(good, a.daily, a.weekly, a.monthly)
    for n in sorted(drop):
        print(("delete " if a.apply else "would delete ") + n)
        if a.apply:
            (a.dir / n).unlink()
            (a.dir / (n + ".sha256")).unlink(missing_ok=True)
    print(f"keeping {len(keep)}, {'deleted' if a.apply else 'would delete'} {len(drop)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
