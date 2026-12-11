"""Run the evaluation harness.

    python -m checkoutlens_eval --split dev --out eval/results [--db]
    CHECKOUTLENS_ALLOW_HELDOUT=1 python -m checkoutlens_eval --split heldout --out eval/results

Writes <date>-<split>.json and .md to --out; with --db also stores the summary in
eval_runs (DATABASE_URL) for the dashboard's evaluation page.
"""

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from .harness import dump, evaluate, summarise, to_markdown


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="checkoutlens_eval")
    ap.add_argument("--split", choices=["dev", "heldout", "heldout_b"], required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None, help="first N scenarios (smoke runs)")
    ap.add_argument("--db", action="store_true", help="also store the summary in eval_runs")
    a = ap.parse_args(argv)
    s = summarise(evaluate(a.split, a.limit))
    a.out.mkdir(parents=True, exist_ok=True)
    stem = f"{dt.date.today().isoformat()}-{a.split}" + (f"-first{a.limit}" if a.limit else "")
    (a.out / f"{stem}.json").write_text(dump(s) + "\n", encoding="utf-8")
    (a.out / f"{stem}.md").write_text(to_markdown(s), encoding="utf-8")
    print(to_markdown(s))
    if a.db:
        import psycopg
        from psycopg.types.json import Jsonb
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            conn.execute(
                """INSERT INTO eval_runs (split, harness_version, detector_version, summary)
                   VALUES (%s, %s, %s, %s)""",
                (a.split, s["harness_version"], s["detector_version"], Jsonb(s)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
