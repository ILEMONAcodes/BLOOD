import pytest

from mi.core.config import Settings
from mi.db.connection import database_url
from mi.wallets.audit import audit_window, fixed_audit_window


def test_direct_url_preserves_channel_binding_and_tls() -> None:
    settings = Settings.from_env({
        "DATABASE_URL": "postgresql://example:fixture@db.example.com/audit?sslmode=require&channel_binding=require",
    })
    url = database_url(settings)
    assert url.drivername == "postgresql+psycopg"
    assert dict(url.query) == {"sslmode": "require", "channel_binding": "require"}


def test_sslmode_translates_for_existing_asyncpg_connections() -> None:
    settings = Settings.from_env({"DATABASE_URL": "postgresql://example:fixture@db.example.com/audit?sslmode=require"})
    url = database_url(settings)
    assert url.drivername == "postgresql+asyncpg"
    assert dict(url.query) == {"ssl": "require"}


def test_audit_window_includes_the_entire_boundary_slot() -> None:
    rows: list[dict[str, object]] = [{"slot": slot} for slot in [100, 98, 98, 97, 96]]
    assert audit_window(rows, 2) == (98, 100)
    with pytest.raises(ValueError, match="No earlier signature"):
        audit_window(rows[:3], 2)


def test_fixed_audit_window_keeps_inclusive_slot_limits() -> None:
    assert fixed_audit_window(None, None) is None
    assert fixed_audit_window(0, 0) == (0, 0)
    assert fixed_audit_window(338341412, 338476088) == (338341412, 338476088)


@pytest.mark.parametrize(("start_slot", "end_slot"), [(1, None), (None, 1), (-1, 2), (2, 1), (1, 2**63)])
def test_fixed_audit_window_rejects_invalid_ranges(start_slot: int | None, end_slot: int | None) -> None:
    with pytest.raises(ValueError, match="Supply both --start-slot and --end-slot"):
        fixed_audit_window(start_slot, end_slot)
