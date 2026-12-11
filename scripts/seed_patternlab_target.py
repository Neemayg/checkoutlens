"""Register (or update) the PatternLab target so the dashboard can start audits.

Usage:
    DATABASE_URL=... python3 scripts/seed_patternlab_target.py http://patternlab:8000

Only a PatternLab target is created here. Third-party targets stay disabled by a
database constraint until the full G3 gate passes and the owner approves them.
"""

import os
import sys
from urllib.parse import urlsplit

import psycopg

TARGET_ID = "tgt_patternlab"


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    base = argv[0].rstrip("/")
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("",):
        print("give the PatternLab base URL, e.g. http://patternlab:8000", file=sys.stderr)
        return 2
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(
            """INSERT INTO targets (id, name, kind, base_url, allowed_hosts, enabled)
               VALUES (%s, 'PatternLab', 'patternlab', %s, ARRAY[%s], true)
               ON CONFLICT (id) DO UPDATE SET base_url = EXCLUDED.base_url,
                   allowed_hosts = EXCLUDED.allowed_hosts, enabled = true""",
            (TARGET_ID, base, parts.hostname))
    print(f"{TARGET_ID} -> {base} (enabled)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
