"""Write the short accuracy summary the app shows, from the recorded evaluation results.

    python3 scripts/build_accuracy.py          write api/checkoutlens_api/static/accuracy.json
    python3 scripts/build_accuracy.py --check  fail if that file does not match the results

The numbers are copied, never typed: the newest development run and the newest independent-wording
run (its closed half only, which nobody here has read).
"""

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
OUT = ROOT / "api" / "checkoutlens_api" / "static" / "accuracy.json"


def summary() -> dict[str, Any]:
    dev = json.loads(sorted(RESULTS.glob("*-dev.json"))[-1].read_text(encoding="utf-8"))
    ext = json.loads(sorted(RESULTS.glob("*-external-*.json"))[-1].read_text(encoding="utf-8"))
    pick = ("positive", "found", "negative", "false_alarms", "recall_ci95")
    return {
        "demo": {"detector": dev["detector_version"], "date": dev["created_at"][:10],
                 "shops": dev["scenarios"],
                 "patterns": {p: {k: m["scenario_level"][k] for k in pick}
                              for p, m in dev["per_pattern"].items()}},
        "wording": {"detector": ext["detector_version"], "date": ext["created_at"][:10],
                    "patterns": {p: {k: m["closed"][k] for k in pick}
                                 for p, m in ext["results"].items()}}}


def main() -> int:
    text = json.dumps(summary(), indent=1) + "\n"
    if "--check" in sys.argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("accuracy.json " + ("matches the results" if same else "is out of date"))
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
