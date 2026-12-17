"""Unit tests for password verification, JWT claims, and CSRF helpers."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.exceptions import UnauthorizedError
from app.core.security import (
    JWT_ALGORITHM,
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    hash_password,
    verify_csrf_double_submit,
    verify_password,
)


def test_argon2_password_hash_and_verification() -> None:
    hashed = hash_password("S3cur3-Export-Pass!")
    assert hashed.startswith("$argon2")
    assert verify_password("S3cur3-Export-Pass!", hashed) is True
    assert verify_password("wrong-password", hashed) is False
    assert verify_password("", hashed) is False
    assert verify_password("anything", "not-a-valid-hash") is False


def test_bcrypt_password_verification() -> None:
    from pwdlib.hashers.bcrypt import BcryptHasher

    bcrypt_hash = BcryptHasher().hash("OperatorPass123")
    assert bcrypt_hash.startswith("$2")
    assert verify_password("OperatorPass123", bcrypt_hash) is True
    assert verify_password("other", bcrypt_hash) is False


def test_jwt_create_and_decode_validates_jti_and_exp() -> None:
    secret = "unit-test-secret-key-with-sufficient-entropy-32"
    token, jti, exp = create_access_token(
        subject="operator",
        secret_key=secret,
        expires_minutes=60,
    )
    claims = decode_access_token(token, secret)
    assert claims.sub == "operator"
    assert claims.jti == jti
    assert claims.exp == exp

    with pytest.raises(UnauthorizedError) as exc_info:
        decode_access_token(token, "wrong-secret-key-0000000000000000")
    assert exc_info.value.code == "INVALID_TOKEN"


def test_jwt_rejects_expired_and_missing_jti_tokens() -> None:
    secret = "unit-test-secret-key-with-sufficient-entropy-32"
    past_exp = int((datetime.now(UTC) - timedelta(minutes=5)).timestamp())

    expired = jwt.encode(
        {"sub": "operator", "jti": "jti-123", "exp": past_exp},
        secret,
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(expired, secret)

    missing_jti = jwt.encode(
        {"sub": "operator", "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp())},
        secret,
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(UnauthorizedError):
        decode_access_token(missing_jti, secret)


def test_csrf_double_submit_helper() -> None:
    token_a = generate_csrf_token()
    token_b = generate_csrf_token()
    assert token_a != token_b
    assert verify_csrf_double_submit(token_a, token_a) is True
    assert verify_csrf_double_submit(token_a, token_b) is False
    assert verify_csrf_double_submit(token_a, None) is False
    assert verify_csrf_double_submit(None, token_a) is False
