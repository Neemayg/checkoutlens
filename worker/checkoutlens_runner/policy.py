"""Fixed request policy for the in-browser guard (architecture §10, L4–L5).

Pure functions, so the decisions can be unit-tested without a browser.
"""

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote, urlsplit

# L5: paths that place orders or take payments. Blocked whatever the journey says.
DENY_PATH_RE = re.compile(
    r"(^|/)(order|orders|place|place-order|placeorder|pay|payment|payments|checkout/confirm"
    r"|confirm-order|transaction|transactions|purchase|buy-now|billing|cancel/done)(/|$|\?|\.)",
    re.IGNORECASE,
)
# L5: hosts of payment gateways (defence in depth; the proxy allowlist is primary).
PAYMENT_HOST_SUFFIXES: tuple[str, ...] = (
    "razorpay.com", "stripe.com", "paypal.com", "paytm.in", "paytm.com", "payu.in",
    "cashfree.com", "phonepe.com", "juspay.in", "ccavenue.com", "instamojo.com",
    "billdesk.com", "braintreegateway.com", "adyen.com", "squareup.com",
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

Verdict = Literal["allow", "blocked_request", "blocked_host", "denied_method"]


def normalise_path(path: str) -> str | None:
    """The path a server will route on: percent-decoded until stable, `;params` dropped, repeated
    slashes collapsed. None when the path hides a separator (encoded / or \\) or will not settle,
    which callers treat as blocked. Rules are applied to this form, never the raw path."""
    p = path or "/"
    for _ in range(4):
        low = p.lower()
        if "%2f" in low or "%5c" in low or "\\" in p:
            return None
        nxt = unquote(p)
        if nxt == p:
            break
        p = nxt
    else:
        return None
    p = "/".join(seg.split(";", 1)[0] for seg in p.split("/"))
    p = re.sub(r"/{2,}", "/", p)
    return p or "/"


@dataclass(frozen=True)
class Allowed:
    method: str
    path_re: re.Pattern[str]


def host_matches(netloc: str, hostname: str, allowed: frozenset[str]) -> bool:
    """An entry `host:port` must match exactly; an entry without a port matches
    that host name on any port."""
    return netloc.lower() in allowed or hostname.lower() in allowed


def relative_path(path: str, prefix: str) -> str | None:
    """`path` relative to the target's base path `prefix` (e.g. /s/sc-1a2b3c), or
    None when it lies outside it. Journey patterns are matched against this."""
    path = path or "/"
    prefix = prefix.rstrip("/")
    if not prefix:
        return path
    if path == prefix:
        return "/"
    if path.startswith(prefix + "/"):
        return path[len(prefix):]
    return None


def decide(method: str, url: str, allowed_hosts: frozenset[str],
           step_allows: tuple[Allowed, ...], path_prefix: str = "") -> Verdict:
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return "allow" if method.upper() in SAFE_METHODS else "denied_method"
    host = parts.netloc.lower()
    hostname = (parts.hostname or "").lower()
    if any(hostname == s or hostname.endswith("." + s) for s in PAYMENT_HOST_SUFFIXES):
        return "blocked_request"
    path = normalise_path(parts.path)
    if path is None or DENY_PATH_RE.search(path):
        return "blocked_request"
    if not host_matches(host, hostname, allowed_hosts):
        return "blocked_host"
    m = method.upper()
    if m in SAFE_METHODS:
        return "allow"
    rel = relative_path(path, path_prefix)
    if rel is not None and any(a.method == m and a.path_re.fullmatch(rel) for a in step_allows):
        return "allow"
    return "denied_method"
