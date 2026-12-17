"""Authentication service handling password login, JWT cookies, CSRF, and revocation."""

import hmac
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError

from app.core.config import AuthMode, Settings
from app.core.exceptions import (
    ForbiddenError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.core.security import (
    TokenClaims,
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    verify_csrf_double_submit,
    verify_password,
)

logger = logging.getLogger(__name__)

REVOKED_JTI_KEY_PREFIX = "revoked_jti:"
SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True, slots=True)
class OperatorSession:
    """Authenticated operator context attached to protected requests."""

    username: str
    auth_mode: AuthMode
    jti: str | None = None
    exp: int | None = None


@dataclass(frozen=True, slots=True)
class LoginResult:
    """Result of a successful login containing session info and tokens for cookies."""

    username: str
    auth_mode: AuthMode
    access_token: str | None
    csrf_token: str


class AuthService:
    """Business logic for single-user authentication and token revocation."""

    def __init__(self, settings: Settings, redis: AsyncRedis) -> None:
        self._settings = settings
        self._redis = redis

    def authenticate(self, username: str, password: str) -> LoginResult:
        """Validate operator credentials and issue JWT + CSRF tokens."""
        if self._settings.AUTH_MODE == "disabled":
            return LoginResult(
                username=self._settings.ADMIN_USERNAME,
                auth_mode="disabled",
                access_token=None,
                csrf_token=generate_csrf_token(),
            )

        username_matches = hmac.compare_digest(username, self._settings.ADMIN_USERNAME)
        password_matches = verify_password(password, self._settings.ADMIN_PASSWORD_HASH)
        if not (username_matches and password_matches):
            raise UnauthorizedError(
                "Invalid username or password.",
                code="INVALID_CREDENTIALS",
            )

        token, _jti, _exp = create_access_token(
            subject=self._settings.ADMIN_USERNAME,
            secret_key=self._settings.APP_SECRET_KEY,
            expires_minutes=self._settings.JWT_EXPIRE_MINUTES,
        )
        return LoginResult(
            username=self._settings.ADMIN_USERNAME,
            auth_mode="single_user",
            access_token=token,
            csrf_token=generate_csrf_token(),
        )

    async def validate_token_and_revocation(self, token: str | None) -> TokenClaims:
        """Verify JWT signature/claims and ensure jti is not revoked in Redis."""
        if not token:
            raise UnauthorizedError("Authentication required.", code="UNAUTHENTICATED")

        claims = decode_access_token(token, self._settings.APP_SECRET_KEY)
        if not hmac.compare_digest(claims.sub, self._settings.ADMIN_USERNAME):
            raise UnauthorizedError("Invalid authentication subject.", code="INVALID_TOKEN")

        if await self.is_jti_revoked(claims.jti):
            raise UnauthorizedError(
                "Authentication token has been revoked.",
                code="TOKEN_REVOKED",
            )
        return claims

    async def is_jti_revoked(self, jti: str) -> bool:
        """Check whether a JWT ID has been revoked in Redis."""
        try:
            exists = await self._redis.exists(f"{REVOKED_JTI_KEY_PREFIX}{jti}")
            return bool(exists)
        except RedisError as exc:
            logger.error("Failed checking Redis token revocation store: %s", exc)
            raise ServiceUnavailableError(
                "Authentication revocation store unavailable.",
                code="AUTH_STORE_UNAVAILABLE",
            ) from exc

    async def revoke_session(self, session: OperatorSession) -> None:
        """Persist JWT jti in Redis until its expiration timestamp."""
        if session.auth_mode != "single_user" or not session.jti or session.exp is None:
            return

        remaining_ttl = max(session.exp - int(datetime.now(UTC).timestamp()), 1)
        try:
            await self._redis.setex(
                f"{REVOKED_JTI_KEY_PREFIX}{session.jti}",
                remaining_ttl,
                "1",
            )
        except RedisError as exc:
            logger.error("Failed persisting revoked JWT jti to Redis: %s", exc)
            raise ServiceUnavailableError(
                "Failed to revoke authentication token.",
                code="AUTH_STORE_UNAVAILABLE",
            ) from exc

    def verify_request_csrf(
        self,
        *,
        method: str,
        cookie_token: str | None,
        header_token: str | None,
    ) -> None:
        """Enforce double-submit CSRF verification on state-changing HTTP methods."""
        if self._settings.AUTH_MODE == "disabled":
            return
        if method.upper() in SAFE_HTTP_METHODS:
            return
        if not verify_csrf_double_submit(cookie_token, header_token):
            raise ForbiddenError(
                "CSRF token missing or invalid.",
                code="CSRF_VALIDATION_FAILED",
            )

    async def inspect_session(self, token: str | None) -> OperatorSession | None:
        """Inspect optional JWT cookie for /auth/me without failing on missing/invalid cookies."""
        if self._settings.AUTH_MODE == "disabled":
            return OperatorSession(
                username=self._settings.ADMIN_USERNAME,
                auth_mode="disabled",
            )

        if not token:
            return None

        try:
            claims = await self.validate_token_and_revocation(token)
        except UnauthorizedError:
            return None

        return OperatorSession(
            username=claims.sub,
            auth_mode="single_user",
            jti=claims.jti,
            exp=claims.exp,
        )
