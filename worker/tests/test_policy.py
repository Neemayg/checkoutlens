"""Unit tests for the request policy (L4 method policy, L5 deny lists)."""

import re

import pytest

from checkoutlens_runner.policy import Allowed, decide

HOSTS = frozenset({"shop.test:8000"})
ADD = (Allowed("POST", re.compile(r"^/cart/add$")),)


@pytest.mark.parametrize(("method", "url", "allows", "verdict"), [
    ("GET", "http://shop.test:8000/cart", (), "allow"),
    ("POST", "http://shop.test:8000/cart/add", ADD, "allow"),
    ("POST", "http://shop.test:8000/cart/add", (), "denied_method"),
    ("POST", "http://shop.test:8000/cart/update", ADD, "denied_method"),
    ("PUT", "http://shop.test:8000/cart/add", ADD, "denied_method"),
    ("POST", "http://shop.test:8000/api/order/place", ADD, "blocked_request"),
    ("POST", "http://shop.test:8000/api/order", ADD, "blocked_request"),
    ("GET", "http://shop.test:8000/payment", (), "blocked_request"),
    ("GET", "http://shop.test:8000/checkout/confirm", (), "blocked_request"),
    ("POST", "http://shop.test:8000/api/pay", ADD, "blocked_request"),
    ("GET", "https://checkout.razorpay.com/v1/checkout.js", (), "blocked_request"),
    ("GET", "https://api.stripe.com/x", (), "blocked_request"),
    ("GET", "http://example.org/", (), "blocked_host"),
    ("GET", "http://shop.test:9000/", (), "blocked_host"),
    ("GET", "http://127.0.0.1:8000/", (), "blocked_host"),
    ("GET", "data:image/png;base64,AAAA", (), "allow"),
    ("GET", "http://shop.test:8000/products/payment-guide-book", (), "allow"),
])
def test_decide(method: str, url: str, allows: tuple[Allowed, ...], verdict: str) -> None:
    assert decide(method, url, HOSTS, allows) == verdict
