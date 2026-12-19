"""Unit tests for the request policy (L4 method policy, L5 deny lists)."""

import re

import pytest

from checkoutlens_runner.policy import Allowed, decide, relative_path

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


@pytest.mark.parametrize(("path", "prefix", "rel"), [
    ("/s/sc-1/cart", "/s/sc-1", "/cart"), ("/s/sc-1", "/s/sc-1", "/"),
    ("/cart", "/s/sc-1", None), ("/s/sc-12/cart", "/s/sc-1", None), ("/cart", "", "/cart"),
])
def test_relative_path(path: str, prefix: str, rel: str | None) -> None:
    assert relative_path(path, prefix) == rel


def test_allow_requests_relative_to_target_base() -> None:
    hosts = frozenset({"shop.test:8000"})
    url = "http://shop.test:8000/s/sc-1/cart/add"
    assert decide("POST", url, hosts, ADD, "/s/sc-1") == "allow"
    # The same path in another store under the same host is not allowed.
    other = "http://shop.test:8000/cart/add"
    assert decide("POST", other, hosts, ADD, "/s/sc-1") == "denied_method"


# Review finding SEC-07: rules must apply to the path the server routes on, not the raw path.
def test_encoded_or_padded_deny_paths_are_still_blocked() -> None:
    from checkoutlens_runner.policy import decide
    hosts = frozenset({"patternlab:3000"})
    for path in ("/p%61yment", "/api/p%61y", "/api/p%2561y", "/api%2fpay", "/api%5cpay",
                 "/api/pay;x=1", "//api//pay", "/account/cancel/%64one"):
        for method in ("GET", "POST"):
            assert decide(method, "http://patternlab:3000" + path, hosts, ()) == \
                "blocked_request", (method, path)
    assert decide("GET", "http://patternlab:3000/s/sc-1/product/caf%C3%A9", hosts, ()) == "allow"
