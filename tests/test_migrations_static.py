"""Static checks on migration 0001 (the live up/down/up test is T0.6 in Docker)."""

from pathlib import Path

MIG = Path(__file__).resolve().parents[1] / "db" / "migrations"
UP = (MIG / "0001_init.up.sql").read_text()
DOWN = (MIG / "0001_init.down.sql").read_text()


def test_up_creates_phase0_tables_only() -> None:
    for t in ("targets", "jobs", "guard_events"):
        assert f"CREATE TABLE {t} " in UP
    assert UP.count("CREATE TABLE") == 3


def test_down_drops_in_dependency_order() -> None:
    order = [DOWN.index(f"DROP TABLE IF EXISTS {t}") for t in ("guard_events", "jobs", "targets")]
    assert order == sorted(order)


def test_third_party_disabled_constraint_present() -> None:
    assert "third_party_disabled_until_g3" in UP
    assert "kind <> 'third_party_public' OR enabled = false" in UP


def test_lease_columns_present() -> None:
    for col in ("lease_owner", "lease_until", "heartbeat_at", "max_attempts"):
        assert col in UP
