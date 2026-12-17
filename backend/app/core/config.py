"""Application settings loaded from environment variables via Pydantic BaseSettings."""

import json
from functools import lru_cache
from typing import Any, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["local", "development", "test", "production"]
AuthMode = Literal["single_user", "disabled"]
LogFormat = Literal["pretty", "json"]

_PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "replace-with-a-long-random-secret-key",
        "replace-with-argon2-or-bcrypt-password-hash",
        "replace-with-fernet-base64-key",
        "changeme",
    }
)


class Settings(BaseSettings):
    """Strongly typed runtime configuration for API and Celery workers."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    APP_NAME: str = "CaptureGrid"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    APP_ENV: AppEnv = "development"
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: LogFormat = "pretty"

    # Security & Authentication
    APP_SECRET_KEY: str = ""
    AUTH_MODE: AuthMode = "single_user"
    ADMIN_USERNAME: str = "operator"
    ADMIN_PASSWORD_HASH: str = ""
    JWT_EXPIRE_MINUTES: int = 480
    JWT_COOKIE_NAME: str = "cg_access_token"
    CSRF_COOKIE_NAME: str = "csrf_token"
    COOKIE_SECURE: bool = False
    CORS_ORIGINS: list[str] = ["http://localhost:5173"]
    FRONTEND_URL: str = "http://localhost:5173"

    # Database & Redis
    DATABASE_URL: str = "postgresql+asyncpg://capturegrid:capturegrid@localhost:5432/capturegrid"
    SYNC_DATABASE_URL: str = "postgresql+psycopg://capturegrid:capturegrid@localhost:5432/capturegrid"
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"

    # Encryption & Storage
    TOKEN_ENCRYPTION_KEY: str = ""
    UPLOAD_DIR: str = "./uploads"
    CAMPAIGN_PDF_MAX_BYTES: int = 10_485_760

    # Discovery, Email Validation & Outreach Guardrails
    CSV_MAX_UPLOAD_BYTES: int = 5_242_880
    CSV_MAX_ROWS: int = 5000
    WEBSITE_CRAWL_MAX_PAGES: int = 5
    WEBSITE_REQUEST_TIMEOUT_SECONDS: int = 10
    WEBSITE_MAX_RESPONSE_BYTES: int = 2_097_152
    WEBSITE_DOMAIN_RATE_LIMIT_SECONDS: float = 1.5
    SMTP_CHECK_ENABLED: bool = False
    SMTP_HELO_DOMAIN: str = "localhost"
    CAMPAIGN_SEND_DELAY_SECONDS: int = 10
    DAILY_SEND_LIMIT: int = 100
    CAMPAIGN_MAX_SEND_ATTEMPTS: int = 3
    IDEMPOTENCY_DISPATCH_LEASE_SECONDS: int = 30

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        """Support JSON list or comma-separated string for CORS_ORIGINS."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ORIGINS JSON value must be a list of strings.")
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("CORS_ORIGINS must be a list of origin strings.")

    @model_validator(mode="after")
    def validate_security_constraints(self) -> "Settings":
        """Enforce production auth, CORS, and secret configuration invariants."""
        if self.APP_ENV == "production" and self.AUTH_MODE == "disabled":
            raise ValueError("AUTH_MODE=disabled is not permitted when APP_ENV=production.")

        if any(origin == "*" for origin in self.CORS_ORIGINS):
            raise ValueError(
                "Wildcard '*' is forbidden in CORS_ORIGINS when credentials are enabled."
            )

        if self.AUTH_MODE == "single_user":
            if self.APP_ENV == "production":
                if (
                    self.APP_SECRET_KEY.strip() in _PLACEHOLDER_SECRETS
                    or len(self.APP_SECRET_KEY.strip()) < 32
                ):
                    raise ValueError(
                        "APP_SECRET_KEY must be set to a strong secret (>=32 chars) in production."
                    )
                if self.ADMIN_PASSWORD_HASH.strip() in _PLACEHOLDER_SECRETS:
                    raise ValueError(
                        "ADMIN_PASSWORD_HASH must be set to a valid hash in production."
                    )
            elif not self.APP_SECRET_KEY.strip():
                raise ValueError(
                    "APP_SECRET_KEY must be configured when AUTH_MODE=single_user."
                )

        if self.JWT_EXPIRE_MINUTES <= 0:
            raise ValueError("JWT_EXPIRE_MINUTES must be positive.")

        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
