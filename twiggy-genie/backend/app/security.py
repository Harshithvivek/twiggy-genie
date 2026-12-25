from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from pwdlib import PasswordHash


password_hash = PasswordHash.recommended()
_dummy_hash = password_hash.hash("not-a-real-user-password")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str | None) -> bool:
    return password_hash.verify(password, hashed_password or _dummy_hash) and hashed_password is not None


def _jwt_settings() -> tuple[str, str, int]:
    secret = os.getenv("JWT_SECRET_KEY", "")
    if len(secret) < 32 or secret.lower().startswith("replace-with"):
        raise RuntimeError("JWT_SECRET_KEY must be configured with at least 32 characters.")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    if algorithm != "HS256":
        raise RuntimeError("Only HS256 JWT signing is configured.")
    try:
        expiry_minutes = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
    except ValueError as exc:
        raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be an integer.") from exc
    if expiry_minutes < 1:
        raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be positive.")
    return secret, algorithm, expiry_minutes


def create_access_token(user_id: int) -> str:
    secret, algorithm, expiry_minutes = _jwt_settings()
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=expiry_minutes),
    }
    return jwt.encode(claims, secret, algorithm=algorithm)


def decode_access_token(token: str) -> int:
    secret, algorithm, _ = _jwt_settings()
    claims = jwt.decode(token, secret, algorithms=[algorithm], options={"require": ["sub", "exp"]})
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        raise jwt.InvalidTokenError("Invalid token subject.")
    return int(subject)
