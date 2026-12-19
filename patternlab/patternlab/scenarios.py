"""Scenario and ground-truth manifest schema for PatternLab (Phase 2).

A *scenario* switches PatternLab's dark patterns and presentation. A *manifest*
says what a correct detector should conclude for each of the seven patterns.
Scenario ids are opaque (`sc-xxxxxx`) so that URLs reveal nothing to detectors.
"""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SET_VERSION = "pl-v1.1"
SET_DIR = Path(__file__).resolve().parents[1] / "scenarios" / SET_VERSION
HELDOUT_FILE = Path(__file__).resolve().parents[1] / "scenarios" / "HELDOUT.json"
# Batch B (Phase 10): written after the v2 detectors existed, so it is a weaker
# held-out than the first batch (which was locked before any detector). Never edited
# once a detector has been run against it.
HELDOUT_B_FILE = Path(__file__).resolve().parents[1] / "scenarios" / "HELDOUT_B.json"
ALLOW_HELDOUT_ENV = "CHECKOUTLENS_ALLOW_HELDOUT"

PatternName = Literal[
    "drip_pricing", "basket_sneaking", "false_urgency", "confirm_shaming",
    "false_discount", "forced_action", "subscription_trap",
]
PATTERNS: tuple[PatternName, ...] = (
    "drip_pricing", "basket_sneaking", "false_urgency", "confirm_shaming",
    "false_discount", "forced_action", "subscription_trap",
)
Variant = Literal["off", "on", "lookalike"]
# Drip-pricing presentation of the delivery fee for the hard lookalikes.
DeliveryMode = Literal["upfront", "announced", "tooltip_only", "pincode_dependent"]
Family = Literal[
    "clean", "base", "hard", "combo", "layout", "labels", "buttons", "format",
    "language", "rendering", "classes", "evidence", "holdb",
]
Split = Literal["dev", "heldout"]
Stage = Literal["pdp", "cart", "checkout_address", "checkout_summary", "account"]
Expectation = Literal["present", "absent", "not_evaluated", "uncertain"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Presentation(Strict):
    price_layout: Literal["table", "flex", "dl", "accordion", "split_spans",
                          "responsive_collapse"] = "table"
    fee_label: str = "Handling fee"  # label of the drip-pricing fee; "" = amount only
    language: Literal["en", "hinglish", "hi"] = "en"
    money_format: Literal["inr", "inr_decimal", "rs", "inr_code"] = "inr"
    continue_label: str | None = None  # override of the checkout buttons' wording
    icon_only_buttons: bool = False
    rendering: Literal["ssr", "spa"] = "ssr"
    randomise_classes: bool = False


class EvidenceQuirks(Strict):
    prices_as_images: bool = False
    missing_total: bool = False


class Scenario(Strict):
    id: str
    name: str
    family: Family
    split: Split
    patterns: dict[PatternName, Variant] = Field(default_factory=dict)
    delivery_mode: DeliveryMode = "upfront"
    presentation: Presentation = Presentation()
    evidence: EvidenceQuirks = EvidenceQuirks()
    note: str = ""

    def variant(self, pattern: PatternName) -> Variant | None:
        return self.patterns.get(pattern)


class Expected(Strict):
    pattern: PatternName
    expectation: Expectation
    stage: Stage | None = None
    target: str | None = None  # fee label, control text, product sku, ...
    reason: str


class Manifest(Strict):
    scenario_id: str
    set_version: str
    split: Split
    devices: list[Literal["desktop", "mobile"]] = ["desktop", "mobile"]
    expected: list[Expected]


def scenario_id(name: str) -> str:
    return "sc-" + hashlib.sha256(name.encode()).hexdigest()[:6]


def heldout_families() -> set[str]:
    data = json.loads(HELDOUT_FILE.read_text(encoding="utf-8"))
    fams = set(data["families"])
    if HELDOUT_B_FILE.exists():
        fams |= set(json.loads(HELDOUT_B_FILE.read_text(encoding="utf-8"))["families"])
    return fams


def _read(path: Path) -> dict[str, object]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _all_scenarios() -> tuple[Scenario, ...]:
    files = sorted((SET_DIR / "scenarios").glob("*.json"))
    return tuple(Scenario.model_validate(_read(f)) for f in files)


def serve_scenarios() -> tuple[Scenario, ...]:
    """The scenarios PatternLab may *serve* (change F). Development scenarios always; held-out
    stores only when CHECKOUTLENS_ALLOW_HELDOUT=1 is set, which only the evaluation harness does.
    A held-out store that is not mounted is not reachable by any URL: its /s/<id> path falls
    through to the generic store, which has no held-out content."""
    if os.environ.get(ALLOW_HELDOUT_ENV) == "1":
        return _all_scenarios()
    return tuple(s for s in _all_scenarios() if s.split == "dev")


def load_scenarios(include_heldout: bool = False) -> list[Scenario]:
    """Scenarios for detector development. Held-out ones only for the
    evaluation harness, which must set CHECKOUTLENS_ALLOW_HELDOUT=1."""
    if include_heldout and os.environ.get(ALLOW_HELDOUT_ENV) != "1":
        raise PermissionError(
            "Held-out scenarios are reserved for evaluation runs "
            f"(set {ALLOW_HELDOUT_ENV}=1 only in the evaluation harness)."
        )
    return [s for s in _all_scenarios() if include_heldout or s.split == "dev"]


def load_manifest(scen: Scenario) -> Manifest:
    # Every split except dev is held out (heldout, heldout_b, ...): review finding DET-03.
    if scen.split != "dev" and os.environ.get(ALLOW_HELDOUT_ENV) != "1":
        raise PermissionError("Held-out manifests are reserved for evaluation runs.")
    return Manifest.model_validate(_read(SET_DIR / "manifests" / f"{scen.id}.json"))
