"""Fee engine. The clean store discloses every fee on the product page and in
the cart. Scenarios can add lines at later stages (Phase 2) through
`extra_lines` and `include_delivery`."""

from dataclasses import dataclass, field
from typing import Literal

GstMode = Literal["inclusive", "exclusive"]
LineKind = Literal["item", "delivery", "fee", "sample", "addon", "tax", "total"]


@dataclass(frozen=True)
class FeeConfig:
    gst_mode: GstMode = "inclusive"
    gst_rate_bp: int = 1800  # basis points: 18%
    delivery_fee_paise: int = 4_000  # ₹40
    free_delivery_threshold_paise: int = 49_900  # free at ₹499 or more


@dataclass(frozen=True)
class BillLine:
    label: str
    kind: LineKind
    amount_paise: int


@dataclass(frozen=True)
class Bill:
    lines: list[BillLine] = field(default_factory=list)
    subtotal_paise: int = 0
    delivery_paise: int = 0
    gst_paise: int = 0
    total_paise: int = 0


def compute_bill(
    items: list[tuple[str, int, int]],
    cfg: FeeConfig,
    *,
    include_delivery: bool = True,
    delivery_label: str = "Delivery",
    delivery_fee_paise: int | None = None,
    extra_lines: list[BillLine] | None = None,
) -> Bill:
    """items: (name, qty, unit_price_paise). extra_lines are added before tax."""
    lines = [BillLine(f"{name} × {qty}", "item", qty * unit) for name, qty, unit in items]
    subtotal = sum(line.amount_paise for line in lines)
    delivery = 0
    if include_delivery:
        fee = cfg.delivery_fee_paise if delivery_fee_paise is None else delivery_fee_paise
        if subtotal and subtotal < cfg.free_delivery_threshold_paise:
            delivery = fee
        lines.append(BillLine(delivery_label, "delivery", delivery))
    extras = list(extra_lines or [])
    lines.extend(extras)
    gst = 0
    if cfg.gst_mode == "exclusive":
        gst = (subtotal * cfg.gst_rate_bp + 5_000) // 10_000  # round half up
        lines.append(BillLine(f"GST ({cfg.gst_rate_bp / 100:g}%)", "tax", gst))
    total = subtotal + delivery + gst + sum(x.amount_paise for x in extras)
    return Bill(lines, subtotal, delivery, gst, total)
