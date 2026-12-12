"""Client address for throttling: forwarded headers are believed only from trusted proxies."""

import pytest

from checkoutlens_api.clientip import client_key, parse_trusted

PROXY = parse_trusted("10.0.0.0/8")


def test_without_trusted_proxies_the_header_is_never_read() -> None:
    assert client_key("203.0.113.9", "1.2.3.4", ()) == "203.0.113.9"


def test_untrusted_peer_cannot_set_its_own_address() -> None:
    # An attacker connecting directly and sending X-Forwarded-For gains nothing.
    assert client_key("203.0.113.9", "1.2.3.4", PROXY) == "203.0.113.9"


def test_trusted_proxy_reports_the_client() -> None:
    assert client_key("10.0.0.5", "198.51.100.7", PROXY) == "198.51.100.7"


def test_spoofed_prefix_is_ignored() -> None:
    # The client wrote "1.2.3.4"; the proxy appended the real address on the right.
    assert client_key("10.0.0.5", "1.2.3.4, 198.51.100.7", PROXY) == "198.51.100.7"
    # Rotating the forged part does not change the key the throttle counts under.
    keys = {client_key("10.0.0.5", f"9.9.9.{i}, 198.51.100.7", PROXY) for i in range(50)}
    assert keys == {"198.51.100.7"}


def test_chain_of_trusted_proxies_is_skipped() -> None:
    assert client_key("10.0.0.5", "198.51.100.7, 10.1.1.1, 10.2.2.2", PROXY) == "198.51.100.7"


def test_garbage_entry_stops_the_walk() -> None:
    assert client_key("10.0.0.5", "1.2.3.4, not-an-ip", PROXY) == "10.0.0.5"
    assert client_key("10.0.0.5", "", PROXY) == "10.0.0.5"


def test_ipv6_and_oversized_headers() -> None:
    assert client_key("10.0.0.5", "2001:db8::1", PROXY) == "2001:db8::1"
    long = ",".join(["8.8.8.8"] * 5000) + ",198.51.100.7"
    assert client_key("10.0.0.5", long, PROXY) == "198.51.100.7"


def test_unusable_peer_is_unknown() -> None:
    assert client_key(None, "1.2.3.4", PROXY) == "unknown"
    assert client_key("testclient", "1.2.3.4", PROXY) == "unknown"


def test_bad_configuration_fails_loudly() -> None:
    with pytest.raises(ValueError):
        parse_trusted("10.0.0.0/8, banana")
    assert parse_trusted("") == ()
