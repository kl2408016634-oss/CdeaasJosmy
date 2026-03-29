"""
Signed session tokens (HS256) for API authentication.

Used for /auth/register and /auth/verify-login.
Production: set JWT_SECRET or CDEAA_JWT_SECRET; default expiry 24h (override JWT_EXPIRY_SECONDS).
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional, Union

import jwt
from fastapi import HTTPException, status

JWT_ALG = "HS256"
JWT_EXP_SECONDS = int(os.getenv("JWT_EXPIRY_SECONDS", str(24 * 3600)))


def jwt_secret() -> str:
    s = (os.getenv("JWT_SECRET") or os.getenv("CDEAA_JWT_SECRET") or "").strip()
    if s:
        return s
    if os.getenv("DEV_MODE", "true").lower() == "true":
        return "cdeaas-dev-only-jwt-secret-not-for-production"
    raise RuntimeError("JWT_SECRET or CDEAA_JWT_SECRET must be set when DEV_MODE=false")


def normalize_bearer_token(s: str) -> str:
    """
    JWS compact form must not contain whitespace; copy/paste or proxies can inject
    newlines/tabs and PyJWT raises DecodeError. Removing all whitespace is safe for JWTs and dev mock tokens.
    """
    return "".join((s or "").strip().split())


def _encode(user_id: str, email: str) -> str:
    now = int(time.time())
    payload: Dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "iat": now,
        "exp": now + JWT_EXP_SECONDS,
    }
    return jwt.encode(payload, jwt_secret(), algorithm=JWT_ALG)


def create_session_token(user_or_id: Union[str, Any], email: Optional[str] = None) -> str:
    """Build JWT. Call as create_session_token(user) or create_session_token(user_id, email)."""
    if hasattr(user_or_id, "id") and hasattr(user_or_id, "email"):
        return _encode(str(user_or_id.id), str(user_or_id.email))
    if email is None:
        raise TypeError(
            "create_session_token(user_id, email) requires email when first arg is not a User-like object"
        )
    return _encode(str(user_or_id), str(email))


def try_decode_session_token(token: str) -> Optional[Dict[str, Any]]:
    """
    Decode app JWT. Returns None if token is not a valid signed JWT for this app.
    Raises HTTPException 401 if signature valid but expired.
    Interior/newline whitespace is removed (compact JWS).
    """
    raw = (token or "").strip()
    token = "".join(raw.split())
    if not token:
        return None
    try:
        return jwt.decode(token, jwt_secret(), algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        )
    except jwt.InvalidTokenError:
        return None


def verify_session_token(token: str) -> Optional[Dict[str, Any]]:
    """Alias of try_decode_session_token (callable name expected by ops / tests)."""
    return try_decode_session_token(token)
