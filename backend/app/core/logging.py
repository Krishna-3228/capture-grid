"""Structured logging with request/task correlation IDs and secret redaction."""

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
_task_id_ctx: ContextVar[str] = ContextVar("task_id", default="-")

_REDACTED = "[REDACTED]"
_SENSITIVE_KEY_FRAGMENTS = (
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "client_secret",
    "password",
    "secret_key",
    "encryption_key",
    "csrf_token",
)
_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_KV_SECRET_PATTERN = re.compile(
    r"((?:authorization|cookie|api_key|access_token|refresh_token|client_secret|password)"
    r"\s*[=:]\s*)([^\s,;]+)",
    re.IGNORECASE,
)

_STANDARD_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


def set_request_id(request_id: str) -> None:
    """Bind the active HTTP request ID to the current async/thread context."""
    _request_id_ctx.set(request_id)


def get_request_id() -> str:
    """Return the active HTTP request ID from context."""
    return _request_id_ctx.get()


def set_task_id(task_id: str) -> None:
    """Bind the active Celery task ID to the current context."""
    _task_id_ctx.set(task_id)


def get_task_id() -> str:
    """Return the active Celery task ID from context."""
    return _task_id_ctx.get()


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_value(value: Any) -> Any:
    """Recursively redact sensitive keys and token patterns in structured values."""
    if isinstance(value, dict):
        return {
            k: (_REDACTED if _is_sensitive_key(str(k)) else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        sanitized = [redact_value(item) for item in value]
        return tuple(sanitized) if isinstance(value, tuple) else sanitized
    if isinstance(value, str):
        masked = _BEARER_PATTERN.sub(rf"\1{_REDACTED}", value)
        return _KV_SECRET_PATTERN.sub(rf"\1{_REDACTED}", masked)
    return value


class SecretRedactionFilter(logging.Filter):
    """Filter that attaches correlation IDs and masks secrets before formatting."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        record.task_id = get_task_id()

        if isinstance(record.msg, str):
            record.msg = redact_value(record.msg)
        if record.args:
            record.args = redact_value(record.args)

        for key in list(record.__dict__.keys()):
            if key not in _STANDARD_RECORD_ATTRS and key not in ("request_id", "task_id"):
                if _is_sensitive_key(key):
                    record.__dict__[key] = _REDACTED
                else:
                    record.__dict__[key] = redact_value(record.__dict__[key])
        return True


class JsonFormatter(logging.Formatter):
    """Single-line JSON log formatter for production and Docker environments."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "task_id": getattr(record, "task_id", "-"),
            "message": record.getMessage(),
        }

        extra = {
            k: v
            for k, v in record.__dict__.items()
            if k not in _STANDARD_RECORD_ATTRS and k not in ("request_id", "task_id")
        }
        if extra:
            payload["extra"] = extra

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


class PrettyFormatter(logging.Formatter):
    """Human-readable log formatter for local development."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        request_id = getattr(record, "request_id", "-")
        task_id = getattr(record, "task_id", "-")
        base = (
            f"{timestamp} | {record.levelname:<8} | {record.name} | "
            f"req={request_id} task={task_id} | {record.getMessage()}"
        )
        if record.exc_info:
            return f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging(settings: Settings) -> None:
    """Configure root logging level, formatter, and secret redaction filter."""
    root_logger = logging.getLogger()
    level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    root_logger.setLevel(level)

    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.addFilter(SecretRedactionFilter())
    handler.setFormatter(
        JsonFormatter() if settings.LOG_FORMAT == "json" else PrettyFormatter()
    )

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for noisy_logger in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
