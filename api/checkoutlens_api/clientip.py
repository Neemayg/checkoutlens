"""Client address for rate limiting, with forwarded headers trusted only from known proxies.

Rules:
- X-Forwarded-For is read only when the direct peer is in the trusted-proxy list.
- The chain is walked from the right (nearest hop first): trusted proxies are skipped and
  the first address that is not trusted is the client. Anything the client wrote to the
  left of that is ignored, so a spoofed prefix cannot change the answer.
- A malformed entry stops the walk and the last good hop (the peer that sent it) is used.
- With no trusted proxies configured, the header is never read.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable

Net = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_trusted(spec: str) -> tuple[Net, ...]:
    """Parse 'ip-or-cidr,ip-or-cidr'. Raises ValueError on a bad entry (fail at start-up)."""
    nets: list[Net] = []
    for part in spec.split(","):
        part = part.strip()
        if part:
            nets.append(ipaddress.ip_network(part, strict=False))
    return tuple(nets)


def _addr(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(text.strip())
    except ValueError:
        return None


def _is_trusted(a: ipaddress.IPv4Address | ipaddress.IPv6Address, nets: Iterable[Net]) -> bool:
    return any(a in n for n in nets)


def client_key(peer: str | None, forwarded_for: str | None, trusted: tuple[Net, ...]) -> str:
    """The key the throttle counts failures under."""
    peer_ip = _addr(peer) if peer else None
    if peer_ip is None:
        return "unknown"
    if not trusted or forwarded_for is None or not _is_trusted(peer_ip, trusted):
        return str(peer_ip)
    current = peer_ip
    hops = [h for h in forwarded_for.split(",")][-32:]       # bounded work
    for raw in reversed(hops):
        hop = _addr(raw)
        if hop is None:
            return str(current)                              # garbage: stop, don't guess
        current = hop
        if not _is_trusted(hop, trusted):
            return str(hop)
    return str(current)
