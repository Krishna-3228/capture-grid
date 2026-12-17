"""FastAPI authentication and CSRF protection dependencies."""

from typing import Annotated

from fastapi import Depends, Request
from redis.asyncio import Redis as AsyncRedis

from app.core.config import Settings
from app.core.redis import get_redis
from app.modules.auth.service import AuthService, OperatorSession


def get_app_settings(request: Request) -> Settings:
    """Return runtime Settings stored on FastAPI application state."""
    settings: Settings = request.app.state.settings
    return settings


def get_auth_service(
    settings: Annotated[Settings, Depends(get_app_settings)],
    redis: Annotated[AsyncRedis, Depends(get_redis)],
) -> AuthService:
    """Construct an AuthService instance for the current request."""
    return AuthService(settings=settings, redis=redis)


async def require_authenticated_operator(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> OperatorSession:
    """Validate single-user JWT cookie, Redis jti revocation, and CSRF token."""
    if settings.AUTH_MODE == "disabled":
        return OperatorSession(
            username=settings.ADMIN_USERNAME,
            auth_mode="disabled",
        )

    token = request.cookies.get(settings.JWT_COOKIE_NAME)
    claims = await auth_service.validate_token_and_revocation(token)

    auth_service.verify_request_csrf(
        method=request.method,
        cookie_token=request.cookies.get(settings.CSRF_COOKIE_NAME),
        header_token=request.headers.get("X-CSRF-Token"),
    )

    return OperatorSession(
        username=claims.sub,
        auth_mode="single_user",
        jti=claims.jti,
        exp=claims.exp,
    )
