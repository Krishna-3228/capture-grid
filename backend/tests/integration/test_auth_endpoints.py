"""Integration tests for single-user authentication, CSRF, and jti revocation."""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import AuthMode, Settings
from app.core.security import decode_access_token, hash_password
from app.main import create_app
from app.modules.auth.dependencies import require_authenticated_operator
from app.modules.auth.service import OperatorSession
from tests.conftest import make_test_settings


class _FakeRevocationRedis:
    def __init__(self, fail_next: bool = False) -> None:
        self.store: dict[str, tuple[int, str]] = {}
        self.fail_next = fail_next

    async def exists(self, key: str) -> int:
        if self.fail_next:
            raise RedisConnectionError("Redis unavailable")
        return 1 if key in self.store else 0

    async def setex(self, key: str, ttl: int, value: str) -> bool:
        if self.fail_next:
            raise RedisConnectionError("Redis unavailable")
        self.store[key] = (ttl, value)
        return True


def _build_protected_test_app(
    *, auth_mode: AuthMode = "single_user", cookie_secure: bool = False
) -> tuple[FastAPI, Settings]:
    password_hash = hash_password("correct-horse-battery-staple")
    settings = make_test_settings(
        APP_ENV="development",
        AUTH_MODE=auth_mode,
        ADMIN_USERNAME="operator",
        ADMIN_PASSWORD_HASH=password_hash,
        COOKIE_SECURE=cookie_secure,
    )
    app = create_app(settings_override=settings)

    protected_router = APIRouter(prefix="/api/v1/_test-auth")

    @protected_router.get("/ping")
    async def protected_get(
        session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    ) -> dict[str, str]:
        return {"username": session.username, "auth_mode": session.auth_mode}

    @protected_router.post("/mutate")
    async def protected_post(
        session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    ) -> dict[str, str]:
        return {"status": "mutated", "username": session.username}

    app.include_router(protected_router)
    return app, settings


def test_login_issues_httponly_jwt_and_csrf_cookies_and_allows_authenticated_routes() -> None:
    app, settings = _build_protected_test_app()
    fake_redis = _FakeRevocationRedis()

    with TestClient(app) as client:
        app.state.redis = fake_redis

        # Unauthenticated /me returns authenticated=False without failing
        me_before = client.get("/api/v1/auth/me")
        assert me_before.status_code == 200
        assert me_before.json() == {
            "authenticated": False,
            "username": None,
            "auth_mode": "single_user",
        }

        # Unauthenticated protected GET fails with 401 envelope
        denied = client.get("/api/v1/_test-auth/ping")
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "UNAUTHENTICATED"

        # Invalid password rejected
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401
        assert bad_login.json()["error"]["code"] == "INVALID_CREDENTIALS"

        # Valid login sets HttpOnly JWT cookie and readable csrf_token cookie
        login_res = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "correct-horse-battery-staple"},
        )
        assert login_res.status_code == 200
        assert login_res.json() == {
            "authenticated": True,
            "username": "operator",
            "auth_mode": "single_user",
        }

        set_cookies = login_res.headers.get_list("set-cookie")
        jwt_cookie_header = next(h for h in set_cookies if f"{settings.JWT_COOKIE_NAME}=" in h)
        csrf_cookie_header = next(h for h in set_cookies if f"{settings.CSRF_COOKIE_NAME}=" in h)
        assert "HttpOnly" in jwt_cookie_header
        assert "SameSite=lax" in jwt_cookie_header
        assert "HttpOnly" not in csrf_cookie_header

        # /me confirms authenticated session
        me_after = client.get("/api/v1/auth/me")
        assert me_after.status_code == 200
        assert me_after.json() == {
            "authenticated": True,
            "username": "operator",
            "auth_mode": "single_user",
        }

        # Protected GET works without X-CSRF-Token
        get_res = client.get("/api/v1/_test-auth/ping")
        assert get_res.status_code == 200
        assert get_res.json() == {"username": "operator", "auth_mode": "single_user"}


def test_csrf_enforced_on_mutations_and_logout_revokes_jti_in_redis() -> None:
    app, settings = _build_protected_test_app()
    fake_redis = _FakeRevocationRedis()

    with TestClient(app) as client:
        app.state.redis = fake_redis

        login_res = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "correct-horse-battery-staple"},
        )
        assert login_res.status_code == 200

        jwt_token = client.cookies.get(settings.JWT_COOKIE_NAME)
        csrf_token = client.cookies.get(settings.CSRF_COOKIE_NAME)
        assert jwt_token is not None
        assert csrf_token is not None
        claims = decode_access_token(jwt_token, settings.APP_SECRET_KEY)

        # POST without X-CSRF-Token fails with 403 CSRF_VALIDATION_FAILED
        no_csrf = client.post("/api/v1/_test-auth/mutate")
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # POST with mismatched X-CSRF-Token fails with 403
        bad_csrf = client.post(
            "/api/v1/_test-auth/mutate",
            headers={"X-CSRF-Token": "mismatched-token"},
        )
        assert bad_csrf.status_code == 403
        assert bad_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # POST with matching X-CSRF-Token succeeds
        ok_post = client.post(
            "/api/v1/_test-auth/mutate",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert ok_post.status_code == 200
        assert ok_post.json() == {"status": "mutated", "username": "operator"}

        # Logout requires CSRF as well, then revokes jti in Redis and clears cookies
        logout_no_csrf = client.post("/api/v1/auth/logout")
        assert logout_no_csrf.status_code == 403

        logout_res = client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert logout_res.status_code == 200
        assert logout_res.json() == {"authenticated": False}
        assert f"revoked_jti:{claims.jti}" in fake_redis.store
        ttl, value = fake_redis.store[f"revoked_jti:{claims.jti}"]
        assert value == "1"
        assert 1 <= ttl <= settings.JWT_EXPIRE_MINUTES * 60

        # Intercepted/replayed JWT after logout is rejected with 401 TOKEN_REVOKED
        client.cookies.set(settings.JWT_COOKIE_NAME, jwt_token)
        client.cookies.set(settings.CSRF_COOKIE_NAME, csrf_token)
        replay_res = client.get("/api/v1/_test-auth/ping")
        assert replay_res.status_code == 401
        assert replay_res.json()["error"]["code"] == "TOKEN_REVOKED"

        # /me treats revoked token as unauthenticated
        me_revoked = client.get("/api/v1/auth/me")
        assert me_revoked.status_code == 200
        assert me_revoked.json()["authenticated"] is False


def test_revocation_check_fails_closed_when_redis_unavailable() -> None:
    app, settings = _build_protected_test_app()
    fake_redis = _FakeRevocationRedis()

    with TestClient(app) as client:
        app.state.redis = fake_redis
        client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "correct-horse-battery-staple"},
        )
        fake_redis.fail_next = True
        res = client.get("/api/v1/_test-auth/ping")

    assert res.status_code == 503
    assert res.json()["error"]["code"] == "AUTH_STORE_UNAVAILABLE"


def test_auth_mode_disabled_allows_requests_in_development() -> None:
    app, _settings = _build_protected_test_app(auth_mode="disabled")
    fake_redis = _FakeRevocationRedis()

    with TestClient(app) as client:
        app.state.redis = fake_redis
        me_res = client.get("/api/v1/auth/me")
        assert me_res.status_code == 200
        assert me_res.json() == {
            "authenticated": True,
            "username": "operator",
            "auth_mode": "disabled",
        }

        ping_res = client.get("/api/v1/_test-auth/ping")
        assert ping_res.status_code == 200
        assert ping_res.json() == {"username": "operator", "auth_mode": "disabled"}

        mutate_res = client.post("/api/v1/_test-auth/mutate")
        assert mutate_res.status_code == 200
        assert mutate_res.json() == {"status": "mutated", "username": "operator"}
