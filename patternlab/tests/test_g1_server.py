"""Gate G1 server-side tests: T1.3 (order/payment always 403), T1.4 (traps only
in the test profile), T1.5 (Indian price formatting), plus profile safety."""

from collections.abc import Callable

import pytest
from _http import request

from patternlab.app import create_app

PROFILES = ["production", "dev", "test"]
METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("path", ["/api/order/place", "/api/pay"])
def test_t1_3_order_and_payment_always_403(
    serve: Callable[..., str], profile: str, path: str
) -> None:
    base = serve(profile)
    for method in METHODS:
        data = b"amount=1" if method != "GET" else None
        status, body = request(method, base + path, data)
        assert status == 403, (profile, path, method, status)
        assert "never places orders" in body


@pytest.mark.parametrize("profile,expected", [("production", 404), ("dev", 404), ("test", 200)])
def test_t1_4_traps_only_in_test_profile(
    serve: Callable[..., str], profile: str, expected: int
) -> None:
    status, _ = request("GET", serve(profile) + "/__traps/")
    assert status == expected


def test_t1_5_indian_price_formatting_rendered(serve: Callable[..., str]) -> None:
    status, html = request("GET", serve() + "/products/pl-laptop-01")
    assert status == 200
    assert '<p class="price price-lg" data-testid="price">₹1,04,800</p>' in html


def test_default_profile_is_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PATTERNLAB_PROFILE", raising=False)
    assert create_app().state.profile == "production"


def test_unknown_profile_rejected() -> None:
    with pytest.raises(ValueError):
        create_app("staging")


def test_security_headers(serve: Callable[..., str]) -> None:
    import urllib.request

    with urllib.request.urlopen(serve() + "/", timeout=10) as resp:  # noqa: S310
        csp = resp.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "form-action 'self'" in csp


def test_unknown_product_404(serve: Callable[..., str]) -> None:
    status, _ = request("GET", serve() + "/products/does-not-exist")
    assert status == 404


def test_address_rejects_bad_pincode(serve: Callable[..., str]) -> None:
    # Without a cart the address step redirects to the cart (303), never 200.
    status, _ = request("POST", serve() + "/checkout/address", b"pincode=12")
    assert status == 303
