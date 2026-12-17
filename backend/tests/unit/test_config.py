"""Unit tests for Pydantic Settings validation and security constraints."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _settings(**kwargs: Any) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_default_auth_mode_and_smtp_flag() -> None:
    settings = _settings(APP_SECRET_KEY="dev-secret-key-for-settings-test")
    assert settings.AUTH_MODE == "single_user"
    assert settings.SMTP_CHECK_ENABLED is False


def test_production_rejects_disabled_auth_mode() -> None:
    with pytest.raises(ValidationError, match="AUTH_MODE=disabled is not permitted"):
        _settings(
            APP_ENV="production",
            AUTH_MODE="disabled",
            APP_SECRET_KEY="a" * 40,
        )


def test_production_rejects_placeholder_secret_and_password_hash() -> None:
    with pytest.raises(ValidationError, match="APP_SECRET_KEY"):
        _settings(
            APP_ENV="production",
            AUTH_MODE="single_user",
            APP_SECRET_KEY="replace-with-a-long-random-secret-key",
            ADMIN_PASSWORD_HASH="$argon2id$v=19$m=65536,t=3,p=4$fake$hash",
        )

    with pytest.raises(ValidationError, match="ADMIN_PASSWORD_HASH"):
        _settings(
            APP_ENV="production",
            AUTH_MODE="single_user",
            APP_SECRET_KEY="p" * 40,
            ADMIN_PASSWORD_HASH="",
        )


def test_cors_rejects_wildcard_origin() -> None:
    with pytest.raises(ValidationError, match="Wildcard '\\*' is forbidden"):
        _settings(
            APP_SECRET_KEY="dev-secret-key-for-settings-test",
            CORS_ORIGINS=["*"],
        )


def test_cors_accepts_comma_separated_and_json_origins() -> None:
    csv_settings = _settings(
        APP_SECRET_KEY="dev-secret-key-for-settings-test",
        CORS_ORIGINS="http://localhost:5173, http://127.0.0.1:5173",
    )
    assert csv_settings.CORS_ORIGINS == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
