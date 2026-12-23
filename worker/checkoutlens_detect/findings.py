"""The finding record shared by all detectors, and its wording rules."""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from checkoutlens_core.constants import BANNED_TERMS, FINDING_STATUS_OBSERVED

Status = Literal["observed", "not_evaluated"]
Confidence = Literal["high", "medium", "low"]
DETECTOR_VERSION = "2.1.0"   # 2.0: Phase 9 adds the v2 patterns; 2.1: review fixes DET-02..13
# Words a finding must never use: the shared banned list plus words that would
# overstate what a detector can know.
FORBIDDEN_WORDS: tuple[str, ...] = (*BANNED_TERMS, "confirmed", "proven", "fraud", "deceptive")


@dataclass
class Finding:
    pattern: str
    device: str
    status: Status
    title: str
    confidence: Confidence | None = None
    stage: str | None = None
    signal_ids: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    signal: dict[str, Any] = field(default_factory=dict)
    explanation: dict[str, Any] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    reason: str | None = None        # why it was not evaluated
    detector: dict[str, str] = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        key = json.dumps([self.pattern, self.device, self.stage, self.status,
                          sorted(self.signal_ids), self.signal.get("target_ref")],
                         sort_keys=True)
        return "sha256:" + hashlib.sha256(key.encode()).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["fingerprint"] = self.fingerprint
        return d


def observed(pattern: str, name: str, device: str, **kw: Any) -> Finding:
    titles = {"drip_pricing": "Drip pricing", "basket_sneaking": "Basket sneaking",
              "false_urgency": "Timer behaviour", "confirm_shaming": "Confirm shaming",
              "false_discount": "Discount claim", "forced_action": "Forced action",
              "subscription_trap": "Cancellation flow"}
    return Finding(pattern=pattern, device=device, status="observed",
                   title=f"{titles[pattern]} {FINDING_STATUS_OBSERVED}",
                   detector={"name": name, "version": DETECTOR_VERSION, "method": "rule"}, **kw)


def not_evaluated(pattern: str, name: str, device: str, reason: str, **kw: Any) -> Finding:
    return Finding(pattern=pattern, device=device, status="not_evaluated",
                   title=f"Not evaluated: {reason.replace('_', ' ')}", reason=reason,
                   detector={"name": name, "version": DETECTOR_VERSION, "method": "rule"}, **kw)


def wording_problems(f: Finding) -> list[str]:
    """Forbidden words anywhere in a finding's text (checked by tests)."""
    import re
    text = json.dumps(f.to_dict(), ensure_ascii=False).lower()
    return [w for w in FORBIDDEN_WORDS
            if re.search(rf"(?<![a-z-]){re.escape(w)}(?![a-z-])", text)]
