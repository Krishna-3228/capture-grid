"""Unit tests for structured logging, secret redaction, and error envelopes."""

import json
import logging

from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import ConflictError
from app.core.logging import JsonFormatter, SecretRedactionFilter, set_request_id
from app.main import create_app


def test_secret_redaction_filter_masks_sensitive_fields_and_tokens() -> None:
    record = logging.LogRecord(
        name="capturegrid.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="Calling API with Bearer supersecrettoken123 and api_key=mysecretapikey",
        args=(),
        exc_info=None,
    )
    record.access_token = "raw-oauth-access-token"
    record.headers = {"Authorization": "Bearer abc.def.ghi", "X-Other": "safe"}

    set_request_id("req_test_123")
    try:
        log_filter = SecretRedactionFilter()
        assert log_filter.filter(record) is True
        formatted = json.loads(JsonFormatter().format(record))
    finally:
        set_request_id("-")

    assert formatted["request_id"] == "req_test_123"
    assert "supersecrettoken123" not in formatted["message"]
    assert "mysecretapikey" not in formatted["message"]
    assert "[REDACTED]" in formatted["message"]
    assert formatted["extra"]["access_token"] == "[REDACTED]"
    assert formatted["extra"]["headers"]["Authorization"] == "[REDACTED]"
    assert formatted["extra"]["headers"]["X-Other"] == "safe"


def test_error_envelope_for_domain_validation_and_unexpected_errors(
    test_settings: Settings,
) -> None:
    app = create_app(settings_override=test_settings)
    router = APIRouter()

    class Payload(BaseModel):
        count: int

    @router.get("/boom-conflict")
    async def boom_conflict() -> None:
        raise ConflictError(
            message="Job is already terminal.",
            code="JOB_ALREADY_TERMINAL",
            details={"job_id": "1234"},
        )

    @router.post("/validate")
    async def validate_payload(body: Payload) -> dict[str, int]:
        return {"count": body.count}

    @router.get("/boom-unhandled")
    async def boom_unhandled() -> None:
        raise RuntimeError("sensitive internal detail")

    app.include_router(router)

    with TestClient(app, raise_server_exceptions=False) as client:
        r_conflict = client.get("/boom-conflict", headers={"X-Request-ID": "req_custom_1"})
        assert r_conflict.status_code == 409
        assert r_conflict.headers["X-Request-ID"] == "req_custom_1"
        assert r_conflict.json() == {
            "error": {
                "code": "JOB_ALREADY_TERMINAL",
                "message": "Job is already terminal.",
                "details": {"job_id": "1234"},
                "request_id": "req_custom_1",
            }
        }

        r_val = client.post("/validate", json={"count": "not-an-int"})
        assert r_val.status_code == 422
        val_body = r_val.json()
        assert val_body["error"]["code"] == "VALIDATION_ERROR"
        assert "errors" in val_body["error"]["details"]
        assert val_body["error"]["request_id"].startswith("req_")

        r_500 = client.get("/boom-unhandled")
        assert r_500.status_code == 500
        err_500 = r_500.json()["error"]
        assert err_500["code"] == "INTERNAL_SERVER_ERROR"
        assert "sensitive internal detail" not in err_500["message"]
