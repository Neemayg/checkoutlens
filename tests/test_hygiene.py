"""T0.5: secrets, browser data, cookies, traces and personal data are caught
before commit. Fixtures are generated at runtime so the repository itself never
contains a key-shaped string."""

import subprocess
import sys
from pathlib import Path

import check_repo_hygiene as hygiene

REPO = Path(__file__).resolve().parents[1]


def _plant(tmp: Path) -> None:
    (tmp / ".env").write_text("POSTGRES_PASSWORD=" + "x" * 12 + "\n")
    (tmp / "trace.zip").write_bytes(b"PK\x03\x04")
    (tmp / "storage_state.json").write_text("{}")
    (tmp / "session-cookies.json").write_text("[]")
    (tmp / "aws.txt").write_text("key=" + "AKIA" + "Q" * 16 + "\n")
    (tmp / "gh.txt").write_text("ghp_" + "a" * 36 + "\n")
    (tmp / "pk.txt").write_text("-----BEGIN " + "RSA PRIVATE KEY-----\nabc\n")
    (tmp / "headers.txt").write_text("Set-Cookie: sid=abc123\n")
    (tmp / "auth.txt").write_text("Authorization: Bearer " + "t" * 24 + "\n")
    (tmp / "contact.txt").write_text("call 9" + "8765 43210\n")
    (tmp / "db.txt").write_text("postgresql://user:" + "secretpw" + "@db/x\n")
    art = tmp / "artefacts"
    art.mkdir()
    (art / "step1.webp").write_bytes(b"RIFF")


EXPECTED = [
    ".env", "trace.zip", "storage_state.json", "session-cookies.json", "aws.txt",
    "gh.txt", "pk.txt", "headers.txt", "auth.txt", "contact.txt", "db.txt",
    "artefacts/step1.webp",
]


def test_t0_5_planted_files_all_caught(tmp_path: Path) -> None:
    _plant(tmp_path)
    files = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    problems = hygiene.scan(files, tmp_path)
    for name in EXPECTED:
        assert any(p.startswith(name + ":") for p in problems), f"not caught: {name}"


def test_t0_5_clean_and_allowed_files_pass(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("POSTGRES_PASSWORD=change-me-locally\n")
    (tmp_path / "notes.md").write_text("Phone +91 00000 00001 is synthetic.\n")
    files = sorted(tmp_path.iterdir())
    assert hygiene.scan(files, tmp_path) == []


def test_t0_5_repository_itself_is_clean() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/check_repo_hygiene.py"],
        cwd=REPO, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_gitignore_blocks_browser_data_and_secrets() -> None:
    paths = [
        ".env", ".env.local", "artefacts/a.webp", "traces/t.zip", "trace.zip",
        "run.har", "storage_state.json", "my-cookies.json", "pgdata/x",
        "test-results/r.txt", "key.pem",
    ]
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", *paths],
        cwd=REPO, capture_output=True, text=True,
    )
    ignored = set(result.stdout.split())
    assert ignored == set(paths), f"not ignored: {set(paths) - ignored}"
    keep = subprocess.run(
        ["git", "check-ignore", "--no-index", ".env.example"], cwd=REPO, capture_output=True
    )
    assert keep.returncode == 1  # .env.example must stay committable


def test_lock_file_hashes_are_skipped_but_nothing_else(tmp_path: Path) -> None:
    phone = "98765" + "43210"
    lock = tmp_path / "a.lock"
    lock.write_text(f"x==1 \\\n    --hash=sha256:{phone}{'a' * 54}\n", encoding="utf-8")
    assert hygiene.scan([lock], tmp_path) == []
    lock.write_text(f"x==1 \\\n    --hash=sha256:{'a' * 64}\n# call {phone}\n", encoding="utf-8")
    assert any("mobile" in p for p in hygiene.scan([lock], tmp_path))
