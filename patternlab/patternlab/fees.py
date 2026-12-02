"""Fee engine. In the clean store every fee is disclosed on the product page and
in the cart before checkout, so the bill never gains a surprise line."""

from dataclasses import dataclass, field
from typing import Literal

GstMode = Literal["inclusive", "exclusive"]


@dataclass(frozen=True)
class FeeConfig:
    gst_mode: GstMode = "inclusive"
    gst_rate_bp: int = 1800  # basis points: 18%
    delivery_fee_paise: int = 4_000  # ₹40
    free_delivery_threshold_paise: int = 49_900  # free at ₹499 or more


@dataclass(frozen=True)
class BillLine:
    label: str
    kind: Literal["item", "delivery", "tax", "total"]
    amount_paise: int


@dataclass(frozen=True)
class Bill:
    lines: list[BillLine] = field(default_factory=list)
    subtotal_paise: int = 0
    delivery_paise: int = 0
    gst_paise: int = 0
    total_paise: int = 0


def compute_bill(items: list[tuple[str, int, int]], cfg: FeeConfig) -> Bill:
    """items: (name, qty, unit_price_paise)."""
    lines = [BillLine(f"{name} × {qty}", "item", qty * unit) for name, qty, unit in items]
    subtotal = sum(line.amount_paise for line in lines)
    delivery = 0
    if subtotal and subtotal < cfg.free_delivery_threshold_paise:
        delivery = cfg.delivery_fee_paise
    lines.append(BillLine("Delivery", "delivery", delivery))
    gst = 0
    if cfg.gst_mode == "exclusive":
        gst = (subtotal * cfg.gst_rate_bp + 5_000) // 10_000  # round half up
        lines.append(BillLine(f"GST ({cfg.gst_rate_bp / 100:g}%)", "tax", gst))
    total = subtotal + delivery + gst
    return Bill(lines, subtotal, delivery, gst, total)
