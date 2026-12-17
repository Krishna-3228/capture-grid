"""Password verification, JWT token utilities with jti/exp claims, and CSRF helpers."""

import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher

from app.core.exceptions import UnauthorizedError

JWT_ALGORITHM = "HS256"

_password_hash = PasswordHash((Argon2Hasher(), BcryptHasher()))


@dataclass(frozen=True, slots=True)
class TokenClaims:
    """Validated claims extracted from a signed access JWT."""

    sub: str
    jti: str
    exp: int


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id (for fixtures and setup scripts)."""
    return _password_hash.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 or bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return _password_hash.verify(plain_password, password_hash)
    except (PwdlibError, ValueError, TypeError):
        return False


def generate_csrf_token() -> str:
    """Generate a cryptographically random double-submit CSRF token."""
    return secrets.token_urlsafe(32)


def verify_csrf_double_submit(
    cookie_token: str | None,
    header_token: str | None,
) -> bool:
    """Compare CSRF cookie and request header tokens in constant time."""
    if not cookie_token or not header_token:
        return False
    return hmac.compare_digest(cookie_token, header_token)


def create_access_token(
    *,
    subject: str,
    secret_key: str,
    expires_minutes: int,
    jti: str | None = None,
) -> tuple[str, str, int]:
    """Create an HS256 JWT with unique jti and expiration timestamp."""
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=expires_minutes)
    token_jti = jti or str(uuid.uuid4())
    exp_ts = int(expires_at.timestamp())

    payload = {
        "sub": subject,
        "jti": token_jti,
        "iat": int(now.timestamp()),
        "exp": exp_ts,
    }
    encoded = jwt.encode(payload, secret_key, algorithm=JWT_ALGORITHM)
    return encoded, token_jti, exp_ts


def decode_access_token(token: str, secret_key: str) -> TokenClaims:
    """Decode and validate an HS256 JWT, returning strongly typed claims."""
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "jti", "exp"]},
        )
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError(
            "Invalid or expired authentication token.",
            code="INVALID_TOKEN",
        ) from exc

    sub = payload.get("sub")
    jti = payload.get("jti")
    exp = payload.get("exp")

    if not isinstance(sub, str) or not sub or not isinstance(jti, str) or not jti:
        raise UnauthorizedError("Invalid authentication token claims.", code="INVALID_TOKEN")
    if not isinstance(exp, int):
        raise UnauthorizedError("Invalid authentication token expiration.", code="INVALID_TOKEN")

    return TokenClaims(sub=sub, jti=jti, exp=exp)
