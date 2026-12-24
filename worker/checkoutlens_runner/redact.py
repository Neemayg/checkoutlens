"""Evidence redaction (architecture §11). Applied before anything is stored.

Bump REDACTION_VERSION whenever these rules change, so stored artefacts can be
re-scanned with the newer rules.
"""

import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import pii

REDACTION_VERSION = "r2"   # r2: names, addresses, UPI, cards, PAN, more phone formats (DET-12)
REDACTED = "[REDACTED]"
SENSITIVE_KEY_RE = re.compile(
    r"token|session|auth|password|passwd|secret|otp|email|phone|mobile|address|name"
    r"|card|upi|cookie|cvv|pan|aadhaar|ssn|dob",
    re.IGNORECASE,
)
QUERY_ALLOWLIST: frozenset[str] = frozenset({"sku", "variant", "qty", "stage", "page"})
MAX_BODY_BYTES = 256 * 1024


def redact_url(url: str, keep: frozenset[str] = QUERY_ALLOWLIST) -> str:
    """Keep scheme, host, path and only allowlisted query parameters; drop fragments."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https"):
        return p.scheme + ":"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                       if k.lower() in keep])
    return urlunsplit((p.scheme, p.netloc, p.path, query, ""))


def redact_json(value: Any) -> Any:
    """Replace the value of every key that looks sensitive, at any depth."""
    if isinstance(value, dict):
        return {k: (REDACTED if SENSITIVE_KEY_RE.search(str(k)) else redact_json(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact_json(v) for v in value]
    return value


def redact_body(body: bytes, content_type: str) -> Any | None:
    """A JSON body, redacted, or None when the body must not be stored."""
    if "json" not in content_type.lower() or len(body) > MAX_BODY_BYTES:
        return None
    try:
        return redact_json(json.loads(body))
    except (ValueError, UnicodeDecodeError):
        return None


_ARIA_VALUE_RE = re.compile(
    r'^(\s*- (?:textbox|searchbox|combobox|spinbutton)\b[^:\n]*):\s.*$', re.MULTILINE)


# Anchored so that one endless word on a page cannot make the search quadratic.
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Indian-style phone numbers: optional +91 and 10 digits, possibly split by spaces or dashes.
PHONE_RE = re.compile(r"(?<![\d,.])(?:\+?91[\s-]?)?\d{5}[\s-]?\d{5}(?![\d,.])")


# Landline / split-format numbers (3-3-4, 3-4-3, 4-3-3 with spaces or dashes), UPI handles
# (name@bank), card-like digit runs (13-19 digits, spaced or dashed) and PAN numbers (review
# DET-12). A bare six-digit number is left: it cannot be told from an amount or an order number.
# PIN codes with a label or inside an address are handled in pii.py.
SPLIT_PHONE_RE = re.compile(r"(?<![\d,.])(?:\+?91[\s-]?)?\d{3,4}[\s-]\d{3,4}[\s-]\d{3,4}(?![\d,.])")
UPI_RE = re.compile(r"(?<![\w.-])[A-Za-z0-9._-]{2,}@[A-Za-z]{2,20}\b")
CARD_RE = re.compile(r"(?<![\d,.])(?:\d[ -]?){12,18}\d(?![\d,.])")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


Known = list[re.Pattern[str]]


def redact_text(text: str, known: Known | None = None) -> str:
    text = pii.redact_names_and_addresses(EMAIL_RE.sub(REDACTED, text), REDACTED, known or [])
    for rx in (UPI_RE, CARD_RE, SPLIT_PHONE_RE, PHONE_RE, PAN_RE):
        text = rx.sub(REDACTED, text)
    return text


def redact_aria(aria: str, known: Known | None = None) -> str:
    """Field values and personal details in an ARIA snapshot become [REDACTED]."""
    aria = _ARIA_VALUE_RE.sub(lambda m: f"{m.group(1)}: {REDACTED}", aria)
    aria = pii.redact_aria_blocks(aria, REDACTED)
    return "\n".join(redact_text(line, known) for line in aria.split("\n"))


def redact_strings(value: Any, known: Known | None = None) -> Any:
    """Apply redact_text to every string in a nested structure (DOM extracts)."""
    if isinstance(value, str):
        return redact_text(value, known)
    if isinstance(value, dict):
        return {k: redact_strings(v, known) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_strings(v, known) for v in value]
    return value
