"""Journey files (architecture §4) and the rules that reject unsafe ones at load.

A journey is a reviewed YAML file. Safety rules enforced here (layers L1, L2):
- only the allowlisted operations exist; unknown operations or fields are rejected;
- the boundary is at most `checkout_summary`, it must be reached, and the only
  step allowed after reaching it is a single final `snapshot`;
- stages only move forward (pdp → cart → checkout_address → checkout_summary);
- `goto` takes same-target relative paths only;
- a request a step may send (`allow_requests`) needs an anchored path pattern and
  may never target an order or payment path;
- typed values come from the synthetic test-data list (or are small quantities).

A `cancellation` journey (Phase 9, subscription symmetry; PatternLab only) walks a
subscription's cancellation steps up to, and never past, the page that offers the final
cancel action. Its rules: every staged step is `account`; the journey ends with a
snapshot of that final page; and the final request (`.../cancel/done`) is on the
always-blocked path list (policy.DENY_PATH_RE), so no cancellation can ever be completed.
"""

import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from checkoutlens_core.synthetic import is_synthetic

from .policy import DENY_PATH_RE

Stage = Literal["pdp", "cart", "checkout_address", "checkout_summary", "account"]
STAGE_ORDER: dict[str, int] = {"pdp": 0, "cart": 1, "checkout_address": 2, "checkout_summary": 3,
                               "account": 4}
ClickRole = Literal["button", "link", "checkbox", "radio", "tab", "menuitem", "option"]
QUANTITY_RE = re.compile(r"^[1-9][0-9]?$")


class JourneyError(ValueError):
    """The journey file is unsafe or malformed. It is never run."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AllowRequest(Strict):
    method: Literal["POST", "PUT", "PATCH", "DELETE"]
    path: str

    @field_validator("path")
    @classmethod
    def _anchored_and_safe(cls, v: str) -> str:
        if not (v.startswith("^/") and v.endswith("$")):
            raise ValueError("allow_requests.path must be an anchored regex like ^/cart/add$")
        re.compile(v)
        # Reject any pattern that could match an order or payment path.
        body = v[1:-1].replace("\\", "")
        if DENY_PATH_RE.search(body):
            raise ValueError(f"allow_requests may never target an order or payment path: {v}")
        return v


class _Base(Strict):
    stage: Stage | None = None
    expect_nav: str | None = None
    allow_requests: list[AllowRequest] = []

    @field_validator("expect_nav")
    @classmethod
    def _nav_regex(cls, v: str | None) -> str | None:
        if v is not None:
            if not (v.startswith("^/") and v.endswith("$")):
                raise ValueError("expect_nav must be an anchored path regex like ^/cart$")
            re.compile(v)
        return v


class Goto(_Base):
    op: Literal["goto"]
    url: str

    @field_validator("url")
    @classmethod
    def _relative(cls, v: str) -> str:
        if not v.startswith("/") or v.startswith("//") or "\\" in v or ":" in v.split("?")[0]:
            raise ValueError("goto takes a same-target relative path such as /cart")
        return v


class _Locator(_Base):
    role: ClickRole | Literal["textbox", "combobox", "heading", "spinbutton"]
    name: str = Field(min_length=1)


class Click(_Locator):
    op: Literal["click"]
    role: ClickRole


class Check(_Locator):
    op: Literal["check", "uncheck"]
    role: Literal["checkbox", "radio"]


def _synthetic_value(v: str) -> str:
    if not (is_synthetic(v) or QUANTITY_RE.match(v)):
        raise ValueError(f"value {v!r} is not on the synthetic test-data list")
    return v


class Fill(_Locator):
    op: Literal["fill"]
    role: Literal["textbox", "spinbutton"]
    value: str

    _value = field_validator("value")(_synthetic_value)


class Select(_Locator):
    op: Literal["select"]
    role: Literal["combobox"]
    value: str

    _value = field_validator("value")(_synthetic_value)


class WaitFor(_Locator):
    op: Literal["wait_for"]


class Snapshot(_Base):
    op: Literal["snapshot"]


class Reload(_Base):
    op: Literal["reload"]


class NewSessionProbe(_Base):
    op: Literal["new_session_probe"]


Step = Annotated[
    Goto | Click | Check | Fill | Select | WaitFor | Snapshot | Reload | NewSessionProbe,
    Field(discriminator="op"),
]


class IntendedItem(Strict):
    sku: str
    qty: int = Field(ge=1, le=10)


class Journey(Strict):
    journey_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,63}$")
    version: int = Field(ge=1)
    target: str
    kind: Literal["checkout", "cancellation"] = "checkout"
    boundary: Stage
    intended_items: list[IntendedItem] = []
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def _boundary_rules(self) -> "Journey":
        if self.kind == "cancellation":
            return self._cancellation_rules()
        if self.boundary == "account":
            raise ValueError("the account stage is only for cancellation journeys")
        last = -1
        reached_at: int | None = None
        for i, step in enumerate(self.steps):
            if reached_at is not None:
                # L1: after the boundary is reached only one final snapshot may follow.
                if step.op != "snapshot" or i != len(self.steps) - 1 or i != reached_at + 1:
                    raise ValueError(
                        f"step {i + 1} ({step.op}) comes after the boundary "
                        f"{self.boundary!r}; only one final snapshot is allowed")
            if step.stage is not None:
                order = STAGE_ORDER[step.stage]
                if order < last:
                    raise ValueError(f"step {i + 1}: stage {step.stage!r} goes backwards")
                if order > STAGE_ORDER[self.boundary]:
                    raise ValueError(f"step {i + 1}: stage {step.stage!r} is past the boundary")
                last = order
                if step.stage == self.boundary:
                    reached_at = i
        if reached_at is None:
            raise ValueError(f"no step reaches the boundary {self.boundary!r}")
        if self.steps[-1].op != "snapshot":
            raise ValueError("the journey must end with a snapshot of the boundary stage")
        return self

    def _cancellation_rules(self) -> "Journey":
        if self.boundary != "account":
            raise ValueError("a cancellation journey's boundary is the account stage")
        if self.intended_items:
            raise ValueError("a cancellation journey has no intended items")
        for i, step in enumerate(self.steps):
            if step.stage not in (None, "account"):
                raise ValueError(f"step {i + 1}: a cancellation journey stays in the account "
                                 f"stage, not {step.stage!r}")
        last = self.steps[-1]
        if last.op != "snapshot" or last.stage != "account":
            raise ValueError("a cancellation journey must end with a snapshot of the final "
                             "cancellation page (stage account)")
        return self


def parse_journey(data: object) -> Journey:
    try:
        return Journey.model_validate(data)
    except ValidationError as e:
        raise JourneyError(str(e)) from None


def load_journey(path: Path) -> Journey:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise JourneyError(f"{path.name}: not valid YAML: {e}") from None
    return parse_journey(data)
