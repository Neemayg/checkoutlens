"""Google sign-in settings: what reaches the API container, and `scripts/demo.sh google`, which
writes them to .env. Runs the real script in a scratch copy; Docker is never called."""

import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from test_stack_topology import BASE, ROOT, _load

ID = "1234-abc.apps.googleusercontent.com"
SECRET = "GOCSPX-not_a-real-one"
OLD = "POSTGRES_USER=checkoutlens\nCL_ADMIN_TOKEN=keep-me\nCL_ALLOWED_EMAILS=friend@example.com\n"
GOOGLE = ("CL_GOOGLE_CLIENT_ID", "CL_GOOGLE_CLIENT_SECRET", "CL_ADMIN_EMAILS", "CL_ALLOWED_EMAILS")


def test_the_stack_passes_the_google_settings_to_the_api_only() -> None:
    services = _load(*BASE)["services"]
    env = services["api"]["environment"]
    for name in GOOGLE:
        assert env[name] == f"${{{name}:-}}", "optional: the stack starts without it"
    assert env["CL_PUBLIC_URL"] == "${CL_PUBLIC_URL:-http://127.0.0.1:8080}"
    for name, svc in services.items():
        if name != "api":
            assert not set(GOOGLE) & set(svc.get("environment", {})), name


def test_the_deployment_overlay_uses_its_https_address() -> None:
    """Session cookies are marked Secure only when the public address is https."""
    env = _load(*BASE, "deploy/docker-compose.prod.yml")["services"]["api"]["environment"]
    assert env["CL_PUBLIC_URL"].startswith("https://${CL_EDGE_HOST")


def test_every_setting_is_in_the_example_and_the_reference() -> None:
    for name in (*GOOGLE, "CL_PUBLIC_URL"):
        assert f"{name}=" in (ROOT / ".env.example").read_text(), name
        assert f"`{name}`" in (ROOT / "docs" / "environment.md").read_text(), name


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "demo.sh", tmp_path / "scripts")
    (tmp_path / ".env").write_text(OLD)
    return tmp_path


def _google(copy: Path, *answers: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(copy / "scripts" / "demo.sh"), "google"],
                          input="".join(a + "\n" for a in answers), capture_output=True,
                          text=True, timeout=30)


def test_it_saves_the_answers_and_keeps_everything_else(copy: Path) -> None:
    r = _google(copy, ID, SECRET, "Boss@Example.com")
    assert r.returncode == 0, r.stdout + r.stderr
    env = (copy / ".env").read_text()
    assert env.startswith(OLD)
    assert f"CL_GOOGLE_CLIENT_ID={ID}\n" in env
    assert f"CL_GOOGLE_CLIENT_SECRET={SECRET}\n" in env
    assert "CL_ADMIN_EMAILS=Boss@Example.com\n" in env
    assert stat.S_IMODE((copy / ".env").stat().st_mode) == 0o600
    assert SECRET not in r.stdout + r.stderr, "the secret is never shown"
    assert [p.name for p in copy.iterdir() if p.name.startswith(".env")] == [".env"]


def test_running_it_again_replaces_the_earlier_answers(copy: Path) -> None:
    _google(copy, ID, SECRET, "boss@example.com")
    assert _google(copy, ID, "GOCSPX-second", "new@example.com").returncode == 0
    env = (copy / ".env").read_text()
    assert env.count("CL_GOOGLE_CLIENT_SECRET=") == env.count("CL_ADMIN_EMAILS=") == 1
    assert "GOCSPX-second" in env and SECRET not in env


@pytest.mark.parametrize("answers", [
    ("not-a-client-id", SECRET, "boss@example.com"),
    (ID, "", "boss@example.com"),
    (ID, "has$dollar", "boss@example.com"),
    (ID, SECRET, "not an address"),
    (ID,),
])
def test_a_wrong_answer_changes_nothing(copy: Path, answers: tuple[str, ...]) -> None:
    r = _google(copy, *answers)
    assert r.returncode == 1 and "Nothing was saved" in r.stdout
    assert (copy / ".env").read_text() == OLD


def test_it_needs_the_first_start_to_have_happened(copy: Path) -> None:
    (copy / ".env").unlink()
    r = _google(copy, ID, SECRET, "boss@example.com")
    assert r.returncode == 1 and "bash scripts/demo.sh" in r.stdout
    assert not (copy / ".env").exists()
