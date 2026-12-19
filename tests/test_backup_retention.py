"""Retention policy for backups (pure logic; the backup and restore scripts are exercised
against the running stack in CI by scripts/stack_backup_test.sh)."""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "backup_retention", Path(__file__).resolve().parents[1] / "scripts" / "backup_retention.py")
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def names(start: datetime, days: int, per_day: int = 2) -> list[str]:
    out = []
    for d in range(days):
        for h in range(per_day):
            t = start - timedelta(days=d, hours=h * 6)
            out.append(f"cl-backup-{t:%Y%m%dT%H%M%SZ}.tar.gpg")
    return out


def test_newest_is_always_kept_and_old_ones_go() -> None:
    files = names(datetime(2026, 12, 12, 23, 0, 0), 200)
    keep, drop = mod.plan(files)
    assert max(files) in keep
    assert len(keep) <= 7 + 4 + 6 and drop
    assert keep.isdisjoint(drop) and keep | drop == set(files)


def test_one_per_day_for_the_recent_days() -> None:
    files = names(datetime(2026, 12, 12, 23, 0, 0), 10, per_day=3)
    keep, _ = mod.plan(files, daily=7, weekly=0, monthly=0)
    days = {mod.stamp(n).date() for n in keep}
    assert len(days) == 7 and len(keep) == 7


def test_monthly_survivors_reach_back_six_months() -> None:
    files = names(datetime(2026, 12, 12, 23, 0, 0), 400, per_day=1)
    keep, _ = mod.plan(files)
    oldest = min(mod.stamp(n) for n in keep)
    assert (oldest.year, oldest.month) == (2026, 7)


def test_unrecognised_names_are_ignored_by_the_plan() -> None:
    keep, drop = mod.plan(["notes.txt", "cl-backup-20261201T000000Z.tar.gpg"])
    assert keep == {"cl-backup-20261201T000000Z.tar.gpg"} and not drop


def test_truncated_backup_never_displaces_a_verified_one(tmp_path: Path) -> None:
    """Review finding REL-02: an unverified (e.g. cut-off) file must not be kept in place of the
    good backup for the same day, and must not be deleted either."""
    import hashlib
    import subprocess
    import sys

    def good(name: str) -> None:
        (tmp_path / name).write_bytes(b"x" * 10)
        digest = hashlib.sha256(b"x" * 10).hexdigest()
        (tmp_path / (name + ".sha256")).write_text(f"{digest}  {name}\n")

    for day in range(12, 19):
        good(f"cl-backup-202612{day:02d}T020000Z.tar.gpg")
    (tmp_path / "cl-backup-20261218T140000Z.tar.gpg").write_bytes(b"cut")   # no .sha256
    script = Path(__file__).resolve().parents[1] / "scripts" / "backup_retention.py"
    r = subprocess.run([sys.executable, str(script), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 3 and "newest backup is unverified" in r.stderr   # newest is the bad one

    (tmp_path / "cl-backup-20261218T140000Z.tar.gpg").rename(
        tmp_path / "cl-backup-20261218T013000Z.tar.gpg")                    # now older than 02:00
    args = [str(tmp_path), "--daily", "3", "--weekly", "0", "--monthly", "0", "--apply"]
    r = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "cl-backup-20261218T020000Z.tar.gpg").exists()       # verified one kept
    assert (tmp_path / "cl-backup-20261218T013000Z.tar.gpg").exists()       # unverified left alone
    assert "left alone" in r.stderr
