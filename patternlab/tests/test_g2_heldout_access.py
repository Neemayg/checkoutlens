"""Change F: held-out PatternLab stores are served only with the explicit evaluation switch.

Covers every way a request could reach a held-out store or its ground truth: the mounted
/s/<id>/ path (with and without the switch, case and encoding variants), the loaders, and the
manifest and ground-truth functions. Neither held-out batch (A: the original seven; B: holdb) may
become development or tuning data: these tests only check access, never detector behaviour.
"""

import importlib

import pytest
from starlette.testclient import TestClient

from patternlab import scenario_set
from patternlab.app import create_app
from patternlab.scenarios import (
    ALLOW_HELDOUT_ENV,
    _all_scenarios,
    load_manifest,
    load_scenarios,
    serve_scenarios,
)


def _split(kind: str) -> list[str]:
    scen = _all_scenarios()
    if kind == "a":
        return [s.id for s in scen if s.split != "dev" and s.family != "holdb"]
    return [s.id for s in scen if s.family == "holdb"]


def _dev_id() -> str:
    return next(s.id for s in _all_scenarios() if s.split == "dev")


@pytest.fixture
def switch_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ALLOW_HELDOUT_ENV, raising=False)


def test_both_held_out_batches_exist() -> None:
    assert len(_split("a")) == 7 and len(_split("b")) > 0   # nothing was moved or dropped


def test_without_the_switch_no_held_out_store_is_mounted(switch_off: None) -> None:
    served = {s.id for s in serve_scenarios()}
    assert served.isdisjoint(_split("a") + _split("b"))
    assert _dev_id() in served


@pytest.mark.parametrize("batch", ["a", "b"])
def test_held_out_paths_do_not_serve_a_store_without_the_switch(
        switch_off: None, batch: str) -> None:
    client = TestClient(create_app("test"), follow_redirects=False)
    for sid in _split(batch):
        for path in (f"/s/{sid}", f"/s/{sid}/", f"/s/{sid}/cart", f"/s/{sid}/checkout/address",
                     f"/s/{sid.upper()}/", f"/s/%2e/{sid}/", f"//s/{sid}/", f"/s/{sid}/../{sid}/",
                     f"/s/{sid}%2f", f"/s/{sid}/static/x"):
            r = client.get(path)
            # not found, a redirect to a mounted path, or the generic store: never the store itself
            assert r.status_code in (301, 302, 307, 308, 404), (path, r.status_code)
            location = r.headers.get("location", "")
            assert not location.rstrip("/").endswith(f"/s/{sid}"), (path, location)
    # the dev store is unaffected
    assert TestClient(create_app("test")).get(f"/s/{_dev_id()}/").status_code == 200


def test_held_out_loaders_refuse_without_the_switch(switch_off: None) -> None:
    held = next(s for s in _all_scenarios() if s.split != "dev")
    with pytest.raises(PermissionError):
        load_scenarios(include_heldout=True)
    with pytest.raises(PermissionError):
        load_manifest(held)
    with pytest.raises(PermissionError):
        scenario_set.manifest_for(held)


@pytest.mark.parametrize("value", ["", "0", "true", "yes", "2", " 1", "1 "])
def test_only_the_exact_value_one_enables_it(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(ALLOW_HELDOUT_ENV, value)
    assert {s.id for s in serve_scenarios()}.isdisjoint(_split("a") + _split("b"))


def test_with_the_switch_the_evaluation_harness_can_serve_both_batches(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_HELDOUT_ENV, "1")
    served = {s.id for s in serve_scenarios()}
    assert set(_split("a") + _split("b")) <= served
    client = TestClient(create_app("test"))
    assert client.get(f"/s/{_split('a')[0]}/").status_code == 200
    assert client.get(f"/s/{_split('b')[0]}/").status_code == 200


def test_the_application_module_does_not_enable_the_switch_itself() -> None:
    import patternlab.app as app_module
    source = importlib.util.find_spec("patternlab.app").origin  # type: ignore[union-attr]
    text = open(source, encoding="utf-8").read()
    assert 'environ["CHECKOUTLENS_ALLOW_HELDOUT"]' not in text and "putenv" not in text
    assert app_module.serve_scenarios is serve_scenarios
