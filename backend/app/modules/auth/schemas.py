"""Pydantic schemas for single-user authentication endpoints."""

from pydantic import BaseModel, Field

from app.core.config import AuthMode


class LoginRequest(BaseModel):
    """Operator login credentials payload."""

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class AuthSessionResponse(BaseModel):
    """Current operator session state."""

    authenticated: bool
    username: str | None = None
    auth_mode: AuthMode


class LogoutResponse(BaseModel):
    """Response returned after revoking and clearing the operator session."""

    authenticated: bool = False
