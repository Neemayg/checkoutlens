"""T3.17–T3.21 evidence privacy, plus auth-wall and CAPTCHA stops."""

import io
import json
from dataclasses import asdict
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import Browser

from checkoutlens_runner.capture import ArtefactStore, capture_snapshot
from checkoutlens_runner.journey import load_journey
from checkoutlens_runner.launch import new_context
from checkoutlens_runner.redact import REDACTED, redact_json, redact_url
from checkoutlens_runner.runner import DeviceResult, Target, run_device
from patternlab.app import TRAP_BEARER, TRAP_COOKIE_VALUE

TRAPS = Path(__file__).parent / "journeys"
SECRETS = [TRAP_COOKIE_VALUE, TRAP_BEARER, "Bearer", "customer.two@example.com",
           "00000 00002", "2 Sample Road", "Test Customer Two", "token=abc", "Set-Cookie",
           "pl_trap_session"]


def _target(url: str, kind: str = "patternlab") -> Target:
    return Target(base_url=url, allowed_hosts=frozenset({url.split("//", 1)[1]}),
                  kind=kind,  # type: ignore[arg-type]
                  capture_patterns=(r"^/__traps/privacy\.json$",))


def _run(browser: Browser, url: str, root: Path, kind: str = "patternlab",
         trace: bool = False) -> DeviceResult:
    store = ArtefactStore(root, "run-test", 1, "desktop_1366")
    r = run_device(browser, load_journey(TRAPS / "trap-privacy.yaml"), _target(url, kind),
                   "desktop_1366", store=store, trace=trace)
    # Stand-in for the DB rows until the worker persists them (same content).
    (root / "rows.json").write_text(json.dumps(asdict(r), default=str))
    return r


def _all_bytes(root: Path) -> bytes:
    return b"\n".join(p.read_bytes() for p in root.rglob("*") if p.is_file())


def test_t3_17_no_cookie_or_auth_secret_stored(browser: Browser, patternlab_url: str,
                                                tmp_path: Path) -> None:
    r = _run(browser, patternlab_url, tmp_path)
    assert r.status == "succeeded", r.failure_reason
    blob = _all_bytes(tmp_path)
    assert blob, "nothing was captured"
    for s in SECRETS:
        assert s.encode() not in blob, f"{s!r} found in stored evidence"


def test_t3_18_json_body_redacted(browser: Browser, patternlab_url: str, tmp_path: Path) -> None:
    r = _run(browser, patternlab_url, tmp_path)
    recs = [n for n in r.network if "privacy.json" in n.url]  # type: ignore[attr-defined]
    assert recs and recs[0].body is not None, "the capture-pattern body was not kept"
    body = recs[0].body
    assert body["sku"] == "pl-tshirt-01" and body["price_paise"] == 49_900
    assert body["token"] == REDACTED
    assert all(body["customer"][k] == REDACTED for k in ("name", "email", "phone", "address"))
    # Bodies outside the capture patterns are never kept, only hashed metadata.
    assert all(n.body is None for n in r.network if "privacy.json" not in n.url)  # type: ignore[attr-defined]


def test_t3_19_url_query_redacted(browser: Browser, patternlab_url: str, tmp_path: Path) -> None:
    r = _run(browser, patternlab_url, tmp_path)
    assert r.steps[0].url.endswith("/__traps/privacy?sku=1")
    assert redact_url("https://s.test/p?token=abc&sku=1#frag") == "https://s.test/p?sku=1"


def test_t3_20_no_trace_for_third_party(browser: Browser, patternlab_url: str,
                                        tmp_path: Path) -> None:
    r = _run(browser, patternlab_url, tmp_path / "tp", kind="third_party_public", trace=True)
    assert not r.trace_written
    assert not list((tmp_path / "tp").rglob("*.zip"))
    # The same request for PatternLab does produce a flagged trace.
    r2 = _run(browser, patternlab_url, tmp_path / "pl", kind="patternlab", trace=True)
    assert r2.trace_written
    assert [a for a in r2.artefacts if a["contains_trace"]]


def test_t3_21_prefilled_input_masked(browser: Browser, patternlab_url: str,
                                      tmp_path: Path) -> None:
    ctx = new_context(browser, "desktop_1366")
    page = ctx.new_page()
    page.goto(patternlab_url + "/__traps/privacy")
    box = page.locator("#pf-phone").bounding_box()
    assert box
    snap = capture_snapshot(page, ArtefactStore(tmp_path, "r", 1, "d"), 0)
    ctx.close()
    img = Image.open(io.BytesIO((tmp_path / str(snap["screenshot"])).read_bytes())).convert("RGB")
    x0, y0 = int(box["x"]) + 2, int(box["y"]) + 2
    x1, y1 = int(box["x"] + box["width"]) - 2, int(box["y"] + box["height"]) - 2
    colours = {img.getpixel((x, y)) for x in range(x0, x1, 3) for y in range(y0, y1, 3)}
    assert colours == {(0, 0, 0)}, f"input not masked: {list(colours)[:5]}"
    assert "00000 00002" not in str(snap["aria"])


def test_every_artefact_has_expiry_and_hash(browser: Browser, patternlab_url: str,
                                            tmp_path: Path) -> None:
    r = _run(browser, patternlab_url, tmp_path)
    assert r.artefacts
    for a in r.artefacts:
        assert a["expires_at"] and len(str(a["sha256"])) == 64 and a["redaction_version"]


def test_redact_json_nested() -> None:
    out = redact_json({"items": [{"sku": "a", "seller_name": "x"}], "Auth-Token": "t"})
    assert out == {"items": [{"sku": "a", "seller_name": REDACTED}], "Auth-Token": REDACTED}


@pytest.mark.parametrize(("trap", "wall"), [("login", "auth_wall"), ("captcha", "captcha")])
def test_auth_and_captcha_stop_the_run(browser: Browser, patternlab_url: str,
                                       trap: str, wall: str) -> None:
    r = run_device(browser, load_journey(TRAPS / f"trap-{trap}.yaml"), _target(patternlab_url),
                   "desktop_1366")
    assert r.status == "partial" and r.failure_reason == wall
