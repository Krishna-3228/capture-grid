"""Unit tests verifying Phase 1 ORM metadata and Alembic offline migration SQL."""

from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command
from app.core.config import get_settings
from app.core.database import Base
from app.modules.jobs import models as _jobs_models  # noqa: F401
from app.modules.settings import models as _settings_models  # noqa: F401


def test_phase1_metadata_contains_only_approved_tables() -> None:
    assert set(Base.metadata.tables.keys()) == {"app_settings", "background_jobs"}


def test_alembic_offline_upgrade_and_downgrade_sql(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("APP_SECRET_KEY", "test-secret-key-for-alembic-offline-test")
    get_settings.cache_clear()
    backend_dir = Path(__file__).resolve().parents[2]
    alembic_ini = backend_dir / "alembic.ini"

    cfg_up = Config(str(alembic_ini))
    cfg_up.set_main_option("script_location", str(backend_dir / "alembic"))
    command.upgrade(cfg_up, "head", sql=True)
    upgrade_sql = capsys.readouterr().out

    assert "CREATE TABLE app_settings" in upgrade_sql
    assert "CREATE TABLE background_jobs" in upgrade_sql
    assert "CONSTRAINT ck_app_settings_singleton_id CHECK (id = 1)" in upgrade_sql
    assert "CONSTRAINT ck_background_jobs_valid_status CHECK" in upgrade_sql
    assert "INSERT INTO app_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING" in upgrade_sql
    assert "ix_background_jobs_undispatched_pending" in upgrade_sql
    assert "WHERE dispatched_at IS NULL" in upgrade_sql

    cfg_down = Config(str(alembic_ini))
    cfg_down.set_main_option("script_location", str(backend_dir / "alembic"))
    command.downgrade(cfg_down, "0001_phase1_core_tables:base", sql=True)
    downgrade_sql = capsys.readouterr().out

    assert "DROP TABLE background_jobs" in downgrade_sql
    assert "DROP TABLE app_settings" in downgrade_sql
