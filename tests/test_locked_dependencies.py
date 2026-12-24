"""Everything pip installs, in the images and in CI, is pinned with hashes (review SEC-06)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQ = ROOT / "docker" / "requirements"
PIN = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[a-z,]+\])?==([^\s;]+)", re.M)


def _pins(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    text = path.read_text(encoding="utf-8")
    for ref in re.findall(r"^-r (\S+)", text, re.M):
        out |= _pins((path.parent / ref).resolve())
    return out | {n.lower().replace("_", "-"): v for n, v in PIN.findall(text)}


def test_every_install_requires_hashes() -> None:
    files = [*(ROOT / "docker").glob("*.Dockerfile"), ROOT / ".github/workflows/ci.yml"]
    seen = 0
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if re.search(r"\bpip install\b", line) and not line.lstrip().startswith("#"):
                seen += 1
                assert "--require-hashes" in line and ".lock" in line, f"{f.name}: {line}"
    assert seen >= 10


def test_locks_cover_their_inputs_and_carry_hashes() -> None:
    inputs = sorted(REQ.glob("*.in"))
    assert len(inputs) == 7
    for i in inputs:
        lock = i.with_suffix(".lock")
        pins = _pins(lock)
        for name, version in _pins(i).items():
            assert pins.get(name) == version, f"{lock.name}: {name}"
        for block in re.split(r"\n(?=[A-Za-z0-9])", lock.read_text(encoding="utf-8").strip()):
            assert "--hash=sha256:" in block, f"{lock.name}: {block[:60]}"


def test_shared_packages_have_one_version_everywhere() -> None:
    seen: dict[str, set[str]] = {}
    for lock in REQ.glob("*.lock"):
        if lock.name in ("audit.lock", "system.lock"):
            continue                    # tools, not part of the application
        for name, version in _pins(lock).items():
            seen.setdefault(name, set()).add(version)
    assert not {n: v for n, v in seen.items() if len(v) > 1}
