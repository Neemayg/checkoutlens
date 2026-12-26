"""The image scan's summary must never pass because a scan is missing."""

import json
import subprocess
import sys
from pathlib import Path

from test_stack_topology import ROOT

CLEAN = {"ArtifactName": "x", "Results": []}
HOLE = {"VulnerabilityID": "CVE-0000-1", "PkgName": "p", "InstalledVersion": "1",
        "FixedVersion": "2", "Severity": "HIGH"}


def _run(folder: Path, *images: str) -> int:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "trivy_summary.py"),
                           str(folder), *images], capture_output=True, timeout=30).returncode


def test_a_missing_report_fails_the_scan(tmp_path: Path) -> None:
    assert _run(tmp_path) != 0, "no reports at all"
    (tmp_path / "api.json").write_text(json.dumps(CLEAN))
    assert _run(tmp_path, "api") == 0
    assert _run(tmp_path, "api", "edge") != 0, "one image was not scanned"


def test_a_known_hole_fails_the_scan(tmp_path: Path) -> None:
    (tmp_path / "api.json").write_text(json.dumps(
        {"Results": [{"Target": "x", "Vulnerabilities": [HOLE]}]}))
    assert _run(tmp_path, "api") != 0


def test_the_workflows_name_every_image_they_build() -> None:
    built = {p.name.removesuffix(".Dockerfile") for p in (ROOT / "docker").glob("*.Dockerfile")}
    assert built == {"api", "runner", "browser", "patternlab", "edge"}
    for f in ("ci.yml", "scheduled-scan.yml"):
        text = (ROOT / ".github" / "workflows" / f).read_text()
        assert "trivy_summary.py trivy-out api worker browser patternlab edge" in text, f
