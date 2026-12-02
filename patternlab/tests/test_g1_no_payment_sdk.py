"""T1.2: PatternLab ships no payment-gateway SDK, script or domain."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

# Gateway names and script hosts that must never appear in PatternLab code,
# templates, static assets or dependencies.
FORBIDDEN = [
    r"razorpay", r"stripe", r"paypal", r"paytm", r"payu", r"cashfree", r"phonepe",
    r"juspay", r"ccavenue", r"instamojo", r"billdesk", r"braintree", r"adyen",
    r"squareup", r"checkout\.com", r"gpay", r"pay\.google\.com", r"apple-pay",
    r"upi://", r"<script[^>]+src=\"https?://",
]


def _files() -> list[Path]:
    return [p for p in ROOT.rglob("*") if p.is_file() and p.resolve() != SELF
            and "__pycache__" not in p.parts]


def test_t1_2_no_gateway_strings() -> None:
    hits = []
    for f in _files():
        text = f.read_text(encoding="utf-8", errors="ignore").lower()
        for pat in FORBIDDEN:
            if re.search(pat, text):
                hits.append(f"{f.relative_to(ROOT)}: {pat}")
    assert hits == []


def test_t1_2_dependencies_are_allowlisted() -> None:
    reqs = (ROOT / "requirements.txt").read_text().splitlines()
    names = {r.split("==")[0].strip().lower() for r in reqs if r and not r.startswith("#")}
    assert names <= {"starlette", "jinja2", "uvicorn", "python-multipart", "markupsafe", "anyio"}


def test_t1_2_no_external_scripts_in_templates() -> None:
    for t in (ROOT / "patternlab" / "templates").rglob("*.html"):
        assert "<script" not in t.read_text(), t
