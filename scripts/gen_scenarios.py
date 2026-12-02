#!/usr/bin/env python3
"""Write the PatternLab scenario set, manifests and manifest JSON schema.

Usage: python scripts/gen_scenarios.py [OUT_DIR]
Default OUT_DIR is patternlab/scenarios/<set version>. The generated files are
committed; a test regenerates them and fails if they differ.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patternlab"))

from patternlab.scenario_set import build, manifest_for  # noqa: E402
from patternlab.scenarios import SET_DIR, SET_VERSION, Manifest  # noqa: E402


def _dump(obj: object) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write(out: Path) -> None:
    (out / "scenarios").mkdir(parents=True, exist_ok=True)
    (out / "manifests").mkdir(parents=True, exist_ok=True)
    index = []
    for scen in build():
        (out / "scenarios" / f"{scen.id}.json").write_text(
            _dump(scen.model_dump(mode="json")), encoding="utf-8")
        (out / "manifests" / f"{scen.id}.json").write_text(
            _dump(manifest_for(scen).model_dump(mode="json")), encoding="utf-8")
        index.append({"id": scen.id, "name": scen.name, "family": scen.family,
                      "split": scen.split})
    (out / "index.json").write_text(
        _dump({"set_version": SET_VERSION, "scenarios": index}), encoding="utf-8")
    (out / "manifest.schema.json").write_text(
        _dump(Manifest.model_json_schema()), encoding="utf-8")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else SET_DIR
    write(target)
    print(f"wrote {target}")
