"""Synthetic test data. Journeys may only type values from this list (enforced
for journey files from Phase 3). No real person's data is ever used."""

import json
from functools import lru_cache
from pathlib import Path

_DATA_FILE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "synthetic_data.json"


@lru_cache(maxsize=1)
def synthetic_values() -> frozenset[str]:
    data = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    values: set[str] = set()
    for entries in data["values"].values():
        values.update(str(v) for v in entries)
    return frozenset(values)


def is_synthetic(value: str) -> bool:
    return value in synthetic_values()
