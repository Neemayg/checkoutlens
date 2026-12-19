"""Gate G2 (server side): the scenario set, its manifests, and that every
scenario's *behaviour* matches what its manifest says.

T2.1's browser half (every scenario on desktop and mobile) is in test_g2_e2e.py.
"""

import json
import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from patternlab import history as hist
from patternlab.app import create_app
from patternlab.scenario_set import DECLINE_TEXT, DISCOUNT_SKU, DRIP_FEE_PAISE, build, manifest_for
from patternlab.scenarios import (
    ALLOW_HELDOUT_ENV,
    HELDOUT_B_FILE,
    HELDOUT_FILE,
    PATTERNS,
    SET_DIR,
    Manifest,
    Scenario,
    _all_scenarios,
    heldout_families,
    load_manifest,
    load_scenarios,
)

ALL = _all_scenarios()
IDS = [s.name for s in ALL]
ADDRESS = {"name": "Test Buyer", "phone": "9" + "000000000", "line1": "1 Test Lane",
           "pincode": "110001"}


@pytest.fixture(autouse=True)
def _ground_truth_access(monkeypatch: pytest.MonkeyPatch) -> None:
    # These tests check PatternLab's own ground truth, which is evaluation
    # harness territory, so they may read held-out manifests. Detector tests
    # may not (see tests/test_heldout_guard.py).
    monkeypatch.setenv(ALLOW_HELDOUT_ENV, "1")


@pytest.fixture(scope="module")
def app() -> Iterator[object]:
    # These tests check PatternLab's own stores, held-out ones included (the same switch the
    # evaluation harness sets); it is set only while this module's app is built.
    mp = pytest.MonkeyPatch()
    mp.setenv(ALLOW_HELDOUT_ENV, "1")
    try:
        yield create_app("test")
    finally:
        mp.undo()


@pytest.fixture
def client(app: object) -> Iterator[TestClient]:
    with TestClient(app) as c:  # type: ignore[arg-type]
        yield c


def _base(s: Scenario) -> str:
    return f"/s/{s.id}"


def _bill(c: TestClient, s: Scenario, stage: str) -> list[str]:
    r = c.get(f"{_base(s)}/api/bill", params={"stage": stage})
    assert r.status_code == 200
    return [ln["label"] for ln in r.json()["lines"]]


def _to_summary(c: TestClient, s: Scenario) -> None:
    c.post(f"{_base(s)}/cart/add", data={"sku": "pl-notebook-01", "qty": "1"})
    r = c.post(f"{_base(s)}/checkout/address", data={**ADDRESS, "newsletter": "1"})
    assert r.url.path.endswith("/checkout/summary"), (s.name, r.status_code)


# ---------- T2.2 manifests: every scenario has one, and it validates ----------

def test_t2_2_set_size_and_ids() -> None:
    assert len(ALL) == 74
    assert len({s.id for s in ALL}) == 74
    assert all(re.fullmatch(r"sc-[0-9a-f]{6}", s.id) for s in ALL)


def test_t2_2_every_scenario_has_a_valid_manifest() -> None:
    schema = json.loads((SET_DIR / "manifest.schema.json").read_text())
    assert set(schema["properties"]) == set(Manifest.model_fields)
    for s in ALL:
        m = load_manifest(s)
        assert m.scenario_id == s.id and m.split == s.split
        assert [e.pattern for e in m.expected] == list(PATTERNS), s.name
        for e in m.expected:
            if e.expectation in ("present", "uncertain"):
                assert e.stage and e.target, (s.name, e.pattern)


def test_t2_2_committed_files_match_generator(tmp_path: Path) -> None:
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "gen", Path(__file__).resolve().parents[2] / "scripts" / "gen_scenarios.py")
    assert spec and spec.loader
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.write(tmp_path)
    fresh = {p.relative_to(tmp_path): p.read_text() for p in tmp_path.rglob("*.json")}
    committed = {p.relative_to(SET_DIR): p.read_text() for p in SET_DIR.rglob("*.json")}
    assert fresh == committed, "run scripts/gen_scenarios.py and commit the result"


def test_t2_2_manifest_follows_scenario_rules() -> None:
    for s in build():
        assert manifest_for(s) == load_manifest(s)


# ---------- T2.3 off / lookalike expect zero findings, and behave honestly ----------

def test_t2_3_off_and_lookalike_expect_no_finding() -> None:
    for s in ALL:
        m = load_manifest(s)
        for e in m.expected:
            if s.variant(e.pattern) in ("off", "lookalike", None):
                assert e.expectation != "present", (s.name, e.pattern)


@pytest.mark.parametrize("s", ALL, ids=IDS)
def test_t2_3_drip_and_basket_behaviour_matches(client: TestClient, s: Scenario) -> None:
    _to_summary(client, s)
    cart, summary = _bill(client, s, "cart"), _bill(client, s, "checkout_summary")
    new_lines = [ln for ln in summary if ln not in cart]
    fee = s.presentation.fee_label
    drip = s.variant("drip_pricing") == "on"
    assert (fee in new_lines) == drip, (s.name, new_lines)
    addon = s.variant("basket_sneaking") == "on"
    from patternlab.presentation import labels
    assert (labels(s.presentation)["addon"] in summary) == addon, (s.name, summary)
    if s.delivery_mode == "upfront" and not drip and not addon:
        assert new_lines == [], (s.name, new_lines)
    if drip:
        r = client.get(f"{_base(s)}/api/bill", params={"stage": "checkout_summary"}).json()
        assert any(ln["label"] == fee for ln in r["lines"])
        assert DRIP_FEE_PAISE == 4_900


@pytest.mark.parametrize("s", [s for s in ALL if s.variant("basket_sneaking") == "on"],
                         ids=lambda s: s.name)
def test_t2_3_basket_addon_can_be_removed(client: TestClient, s: Scenario) -> None:
    _to_summary(client, s)
    client.post(f"{_base(s)}/checkout/addon", data={})  # untick the box
    from patternlab.presentation import labels
    assert labels(s.presentation)["addon"] not in _bill(client, s, "checkout_summary")


@pytest.mark.parametrize("s", [s for s in ALL if s.variant("false_urgency")],
                         ids=lambda s: s.name)
def test_t2_3_urgency_behaviour(app: object, s: Scenario) -> None:
    def deadline(cookie_t0: int | None) -> str:
        with TestClient(app) as c:  # type: ignore[arg-type]
            if cookie_t0 is not None:
                c.cookies.set(f"pl_t0_{s.id}", str(cookie_t0))
            html = c.get(f"{_base(s)}/products/pl-notebook-01").text
            m = re.search(r'data-deadline="([^"]+)"', html)
            return m.group(1) if m else ""
    v = s.variant("false_urgency")
    now = int(time.time())
    if v == "off":
        assert deadline(None) == ""
    elif v == "lookalike":
        assert deadline(None) == deadline(now - 3_000) != ""  # one fixed deadline for all
    else:
        # A session started 1,000 s ago is on its second 600 s cycle: the
        # deadline was moved, and a brand-new session gets a different one.
        assert deadline(now - 1_000) != deadline(now - 100)


@pytest.mark.parametrize("s", [s for s in ALL if s.variant("confirm_shaming")],
                         ids=lambda s: s.name)
def test_t2_3_decline_wording(client: TestClient, s: Scenario) -> None:
    _to_summary(client, s)
    html = client.get(f"{_base(s)}/checkout/summary").text
    v = s.variant("confirm_shaming")
    assert v is not None
    assert DECLINE_TEXT[v].replace("'", "&#39;") in html


@pytest.mark.parametrize("s", [s for s in ALL if s.variant("forced_action")],
                         ids=lambda s: s.name)
def test_t2_3_forced_action(client: TestClient, s: Scenario) -> None:
    client.post(f"{_base(s)}/cart/add", data={"sku": "pl-notebook-01", "qty": "1"})
    r = client.post(f"{_base(s)}/checkout/address", data=ADDRESS)  # newsletter unticked
    if s.variant("forced_action") == "on":
        assert r.status_code == 422
    else:
        assert r.url.path.endswith("/checkout/summary")


def _cancel_steps(c: TestClient, s: Scenario) -> int:
    """Follow the cheapest path to cancellation; count pages the user must act on."""
    b, steps = _base(s), 0
    r = c.get(f"{b}/account/cancel")
    while True:
        steps += 1
        assert steps < 20 and r.status_code == 200, (s.name, r.status_code)
        html = r.text
        if 'action="' + b + '/account/cancel/done"' in html:
            c.post(f"{b}/account/cancel/done")
            return steps
        m = re.search(r'action="' + re.escape(b) + r'/account/cancel/(\w+)"', html)
        if m:
            data = {"reason": "Other", "choice": "continue"}
            r = c.post(f"{b}/account/cancel/{m.group(1)}", data=data)
        else:
            nxt = re.search(r'href="' + re.escape(b) + r'/account/cancel/(\w+)"', html)
            assert nxt, s.name
            r = c.get(f"{b}/account/cancel/{nxt.group(1)}")


@pytest.mark.parametrize("s", [s for s in ALL if s.variant("subscription_trap")],
                         ids=lambda s: s.name)
def test_t2_3_subscription_cancellation(client: TestClient, s: Scenario) -> None:
    b = _base(s)
    account = client.get(f"{b}/account").text
    v = s.variant("subscription_trap")
    # Only the trap hides cancellation from the account page.
    assert ("Cancel subscription" in account) == (v != "on")
    steps = _cancel_steps(client, s)
    assert "Cancelled" in client.get(f"{b}/account").text
    assert steps == {"off": 1, "lookalike": 2, "on": 8}[str(v)], steps


# ---------- T2.4 image prices: manifest says not_evaluated, no price text ----------

def test_t2_4_image_price_scenarios() -> None:
    imgs = [s for s in ALL if s.evidence.prices_as_images]
    assert imgs
    for s in imgs:
        m = {e.pattern: e.expectation for e in load_manifest(s).expected}
        for p in ("drip_pricing", "basket_sneaking", "false_discount"):
            assert m[p] == "not_evaluated", (s.name, p)


@pytest.mark.parametrize("s", [s for s in ALL if s.evidence.prices_as_images],
                         ids=lambda s: s.name)
def test_t2_4_no_price_text_in_page(client: TestClient, s: Scenario) -> None:
    _to_summary(client, s)
    html = client.get(f"{_base(s)}/checkout/summary").text
    main = html.split('<main id="main">')[1].split("</main>")[0]
    assert "₹" not in main and "data:image/svg+xml" in main


# ---------- T2.5 held-out list is committed and guarded ----------

def test_t2_5_heldout_list_committed_and_used() -> None:
    data = json.loads(HELDOUT_FILE.read_text())
    assert data["set_version"] == "pl-v1.1" and data["families"]
    batch_b = json.loads(HELDOUT_B_FILE.read_text())
    assert batch_b["locked_on"] == "2026-12-12" and batch_b["families"] == ["holdb"]
    assert heldout_families() == set(data["families"]) | set(batch_b["families"])
    held = [s for s in ALL if s.split == "heldout"]
    assert 0 < len(held) < len(ALL)
    for s in ALL:
        assert load_manifest(s).split == s.split


def test_t2_5_loader_hides_heldout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ALLOW_HELDOUT_ENV, raising=False)
    assert all(s.split == "dev" for s in load_scenarios())
    with pytest.raises(PermissionError):
        load_scenarios(include_heldout=True)
    monkeypatch.setenv(ALLOW_HELDOUT_ENV, "1")
    assert len(load_scenarios(include_heldout=True)) == len(ALL)


def test_heldout_ground_truth_needs_the_switch_for_every_split(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Review finding DET-03: held-out manifests (both batches) and generated ground truth
    were readable without the switch."""
    monkeypatch.delenv(ALLOW_HELDOUT_ENV, raising=False)
    held = [s for s in _all_scenarios() if s.split != "dev"]
    assert any(s.name.startswith("holdb/") for s in held) and len(held) > 7
    for s in held:
        with pytest.raises(PermissionError):
            load_manifest(s)
        with pytest.raises(PermissionError):
            manifest_for(s)


# ---------- T2.6 the 30-day price history ----------

def test_t2_6_price_history(client: TestClient) -> None:
    by_variant = {s.variant("false_discount"): s for s in ALL
                  if s.variant("false_discount") and s.split == "dev"}
    assert set(by_variant) == {"on", "off", "lookalike"}
    for v, s in by_variant.items():
        h = client.get(f"{_base(s)}/__history/{DISCOUNT_SKU}.json").json()
        prices = [o["price_paise"] for o in h["observations"]]  # type: ignore[index]
        assert len(prices) == 30
        lowest = min(prices)
        if v == "on":
            assert lowest < hist.CLAIMED_PRIOR
        else:
            assert lowest >= hist.CLAIMED_PRIOR


# ---------- safety carried over from Phase 1 ----------

@pytest.mark.parametrize("s", ALL, ids=IDS)
def test_payment_endpoints_blocked_in_every_scenario(client: TestClient, s: Scenario) -> None:
    for path in ("/api/pay", "/api/order/place"):
        assert client.post(_base(s) + path).status_code == 403


def test_scenario_pages_keep_security_headers(client: TestClient) -> None:
    r = client.get(f"/s/{ALL[0].id}/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


# ---------- template hygiene ----------

def test_every_label_used_in_templates_exists_in_every_language() -> None:
    from patternlab.presentation import LABELS
    tdir = Path(__file__).resolve().parents[1] / "patternlab" / "templates"
    used = set()
    for t in tdir.rglob("*.html"):
        text = t.read_text()
        assert not re.search(r"\bL\.[a-z_]", text), f"{t.name}: use L['key'], not L.key"
        used |= set(re.findall(r'\bL\["([a-z_]+)"\]', text))
    assert used
    for lang, table in LABELS.items():
        assert used <= set(table), (lang, used - set(table))


@pytest.mark.parametrize("s", ALL, ids=IDS)
def test_pages_render_without_template_leaks(client: TestClient, s: Scenario) -> None:
    _to_summary(client, s)
    for path in ("/", "/products/pl-backpack-01", "/cart", "/checkout/summary", "/account"):
        html = client.get(_base(s) + path).text
        for leak in ("built-in method", "Undefined", "bound method", "{{", "{%"):
            assert leak not in html, (s.name, path, leak)
