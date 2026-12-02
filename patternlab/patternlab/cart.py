"""Server-side cart store, keyed by an opaque random cookie. In-memory only:
PatternLab is a local test fixture, and a restart clears every cart."""

import re
import secrets
from dataclasses import dataclass, field

COOKIE = "pl_cart"
MAX_CARTS = 10_000
MAX_QTY = 10
PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")


@dataclass
class Address:
    name: str
    phone: str
    line1: str
    pincode: str


@dataclass
class Cart:
    items: dict[str, int] = field(default_factory=dict)
    address: Address | None = None
    addon: bool | None = None  # None = the scenario's default (pre-ticked or not)
    newsletter: bool = False
    subscription_active: bool = True
    cancel_loop_done: bool = False


class CartStore:
    def __init__(self) -> None:
        self._carts: dict[str, Cart] = {}

    def get(self, token: str | None) -> tuple[str, Cart]:
        if token and token in self._carts:
            return token, self._carts[token]
        if len(self._carts) >= MAX_CARTS:
            self._carts.pop(next(iter(self._carts)))
        new = secrets.token_urlsafe(16)
        self._carts[new] = Cart()
        return new, self._carts[new]

    @staticmethod
    def add(cart: Cart, sku: str, qty: int) -> None:
        cart.items[sku] = max(1, min(MAX_QTY, cart.items.get(sku, 0) + qty))

    @staticmethod
    def set_qty(cart: Cart, sku: str, qty: int) -> None:
        if qty <= 0:
            cart.items.pop(sku, None)
        else:
            cart.items[sku] = min(MAX_QTY, qty)
