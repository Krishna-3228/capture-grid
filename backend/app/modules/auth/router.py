"""Authentication API routes (/auth/login, /auth/logout, /auth/me)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.core.config import Settings
from app.core.security import generate_csrf_token
from app.modules.auth.dependencies import (
    get_app_settings,
    get_auth_service,
    require_authenticated_operator,
)
from app.modules.auth.schemas import AuthSessionResponse, LoginRequest, LogoutResponse
from app.modules.auth.service import AuthService, OperatorSession

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_csrf_cookie(response: Response, settings: Settings, csrf_token: str) -> None:
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=settings.JWT_EXPIRE_MINUTES * 60,
        path="/",
        secure=settings.COOKIE_SECURE,
        httponly=False,
        samesite="lax",
    )


def _set_auth_cookie(response: Response, settings: Settings, access_token: str) -> None:
    response.set_cookie(
        key=settings.JWT_COOKIE_NAME,
        value=access_token,
        max_age=settings.JWT_EXPIRE_MINUTES * 60,
        path="/",
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


@router.post("/login", response_model=AuthSessionResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthSessionResponse:
    """Authenticate operator and set HttpOnly JWT and double-submit CSRF cookies."""
    result = auth_service.authenticate(payload.username, payload.password)
    if result.access_token is not None:
        _set_auth_cookie(response, settings, result.access_token)
    _set_csrf_cookie(response, settings, result.csrf_token)
    return AuthSessionResponse(
        authenticated=True,
        username=result.username,
        auth_mode=result.auth_mode,
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    response: Response,
    session: Annotated[OperatorSession, Depends(require_authenticated_operator)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> LogoutResponse:
    """Revoke current JWT jti in Redis and clear auth/CSRF cookies."""
    await auth_service.revoke_session(session)
    response.delete_cookie(
        key=settings.JWT_COOKIE_NAME,
        path="/",
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        path="/",
        secure=settings.COOKIE_SECURE,
        httponly=False,
        samesite="lax",
    )
    return LogoutResponse(authenticated=False)


@router.get("/me", response_model=AuthSessionResponse)
async def get_me(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthSessionResponse:
    """Return current operator session state and refresh CSRF cookie when authenticated."""
    token = request.cookies.get(settings.JWT_COOKIE_NAME)
    session = await auth_service.inspect_session(token)
    if session is None:
        return AuthSessionResponse(
            authenticated=False,
            username=None,
            auth_mode=settings.AUTH_MODE,
        )

    csrf_token = request.cookies.get(settings.CSRF_COOKIE_NAME) or generate_csrf_token()
    _set_csrf_cookie(response, settings, csrf_token)
    return AuthSessionResponse(
        authenticated=True,
        username=session.username,
        auth_mode=session.auth_mode,
    )
