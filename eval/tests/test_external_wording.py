"""External wording test (review DET-04). Needs the texts from eval/external/fetch.sh; CI fetches
them and must not skip this."""

import os
from pathlib import Path

import pytest
from playwright.sync_api import Browser

from checkoutlens_eval import external

if not (external.DATA / "dataset.tsv").exists() and os.environ.get("CI") != "true":
    pytest.skip("run eval/external/fetch.sh first", allow_module_level=True)


def test_a_changed_source_file_is_refused(tmp_path: Path) -> None:
    for n in external.SHA256:
        (tmp_path / n).write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="not the pinned file"):
        external.load(tmp_path)


def test_external_wording_does_not_regress(browser: Browser) -> None:
    """Floors on the open half only. The closed half is run and reported, never tuned to."""
    s, notes = external.run(browser=browser)
    print(external.to_markdown(s))
    for name, floor in (("confirm_shaming", 53), ("countdown", 48)):
        r = s["results"][name]
        assert r["open"]["found"] >= floor, notes
        assert r["open"]["false_alarms"] == 0, notes
    closed = {external.digest(t)[:12] for v in external.load().values() for t in v
              if external.half(t) == "closed"}
    shown = "\n".join(notes)
    assert not any(t in shown for v in external.load().values() for t in v
                   if external.digest(t)[:12] in closed and len(t) > 30)
