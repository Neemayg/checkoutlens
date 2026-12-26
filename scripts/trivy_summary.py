#!/usr/bin/env python3
"""Summarise Trivy JSON reports and fail if any HIGH/CRITICAL fixable vulnerability remains.

    python3 scripts/trivy_summary.py <dir with <image>.json files> [image ...]

Fails if a named image has no report, or if there is no report at all.

Prints one CI annotation with the findings (package, id, installed, fixed) so the cause is
visible without opening the raw log. Entries in scripts/trivy_accepted.txt (one CVE id per line,
with a reason after '#') are reported as accepted instead of failing; keep that file short.
"""

import json
import sys
from pathlib import Path


def accepted() -> set[str]:
    f = Path(__file__).with_name("trivy_accepted.txt")
    if not f.exists():
        return set()
    ids = (ln.split("#")[0].strip() for ln in f.read_text().splitlines())
    return {i for i in ids if i}


def main(argv: list[str]) -> int:
    root = Path(argv[0])
    ok = accepted()
    bad: list[str] = []
    missing = [i for i in argv[1:] if not (root / f"{i}.json").exists()]
    if missing or not any(root.glob("*.json")):
        print(f"::error title=image scan::no report for: {', '.join(missing) or 'any image'}")
        return 1
    for rep in sorted(root.glob("*.json")):
        data = json.loads(rep.read_text())
        for res in data.get("Results") or []:
            for v in res.get("Vulnerabilities") or []:
                if v["VulnerabilityID"] in ok:
                    continue
                where = v.get("PkgPath") or res.get("Target", "?")
                bad.append(f"{rep.stem}:{v['PkgName']}@{where} {v['InstalledVersion']} "
                           f"{v['VulnerabilityID']} {v['Severity']} fix={v.get('FixedVersion')}")
    for line in bad:
        print(line)
    if bad:
        # Compact: one entry per image and package, so the annotation holds all of them.
        short = sorted({f"{b.split()[0]}->{b.split()[-1][4:]}" for b in bad})
        print("::error title=image scan::" + " | ".join(short)[:1400])
        return 1
    print("no fixable HIGH/CRITICAL vulnerabilities in any image")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
