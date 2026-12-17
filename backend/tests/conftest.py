"""Shared pytest fixtures for Unit 2+ backend tests."""

from typing import Any

import pytest

from app.core.config import Settings


def make_test_settings(**overrides: Any) -> Settings:
    """Construct Settings isolated from any local .env file."""
    defaults: dict[str, Any] = {
        "_env_file": None,
        "APP_ENV": "test",
        "LOG_LEVEL": "INFO",
        "LOG_FORMAT": "json",
        "APP_SECRET_KEY": "test-secret-key-at-least-32-chars-long-001",
        "AUTH_MODE": "single_user",
        "ADMIN_USERNAME": "operator",
        "ADMIN_PASSWORD_HASH": "$2b$12$placeholderhashvalueforunitestingonly000000000000000",
        "COOKIE_SECURE": False,
        "CORS_ORIGINS": ["http://localhost:5173"],
        "DATABASE_URL": "postgresql+asyncpg://capturegrid:capturegrid@localhost:5432/capturegrid",
        "SYNC_DATABASE_URL": "postgresql+psycopg://capturegrid:capturegrid@localhost:5432/capturegrid",
        "REDIS_URL": "redis://localhost:6379/0",
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated Settings suitable for unit/integration tests."""
    return make_test_settings()
