"""Integration tests for /api/v1/health/live and /api/v1/health/ready."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_test_settings


class _FakeAsyncSession:
    def __init__(self, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    async def execute(self, _statement: object) -> int:
        if self._should_fail:
            raise ConnectionError("PostgreSQL unreachable")
        return 1


def _make_session_factory(
    should_fail: bool = False,
) -> Callable[[], AbstractAsyncContextManager[_FakeAsyncSession]]:
    @asynccontextmanager
    async def _factory() -> AsyncIterator[_FakeAsyncSession]:
        yield _FakeAsyncSession(should_fail=should_fail)

    return _factory


class _FakeAsyncRedis:
    def __init__(self, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    async def ping(self) -> bool:
        if self._should_fail:
            raise ConnectionError("Redis unreachable")
        return True


def test_health_live_succeeds_even_when_db_and_redis_fail() -> None:
    app = create_app(settings_override=make_test_settings(APP_VERSION="0.1.0"))
    with TestClient(app) as client:
        app.state.async_session_factory = _make_session_factory(should_fail=True)
        app.state.redis = _FakeAsyncRedis(should_fail=True)

        response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive", "version": "0.1.0"}


def test_health_ready_returns_200_when_database_and_redis_are_ok() -> None:
    app = create_app(settings_override=make_test_settings())
    with TestClient(app) as client:
        app.state.async_session_factory = _make_session_factory(should_fail=False)
        app.state.redis = _FakeAsyncRedis(should_fail=False)

        response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok", "redis": "ok"}


def test_health_ready_returns_503_when_database_fails() -> None:
    app = create_app(settings_override=make_test_settings())
    with TestClient(app) as client:
        app.state.async_session_factory = _make_session_factory(should_fail=True)
        app.state.redis = _FakeAsyncRedis(should_fail=False)

        response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "database": "error", "redis": "ok"}


def test_health_ready_returns_503_when_redis_fails() -> None:
    app = create_app(settings_override=make_test_settings())
    with TestClient(app) as client:
        app.state.async_session_factory = _make_session_factory(should_fail=False)
        app.state.redis = _FakeAsyncRedis(should_fail=True)

        response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "database": "ok", "redis": "error"}
