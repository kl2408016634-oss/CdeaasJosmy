"""
Signed session tokens (HS256) for API authentication.

Used for /auth/register and /auth/verify-login.
Production: set JWT_SECRET or CDEAA_JWT_SECRET; default expiry 24h (override JWT_EXPIRY_SECONDS).
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional, Union

import jwt
from fastapi import HTTPException, status

JWT_ALG = "HS256"
JWT_EXP_SECONDS = int(os.getenv("JWT_EXPIRY_SECONDS", str(24 * 3600)))

_log = logging.getLogger(__name__)


def _jwt_secret_from_env() -> str:
    """Load secret from env; trim whitespace; first non-empty wins."""
    for key in ("JWT_SECRET", "CDEAA_JWT_SECRET"):
        raw = os.getenv(key)
        if raw is None:
            continue
        s = str(raw).strip()
        if s:
            return s
    return ""


def jwt_secret() -> str:
    """
    Return signing key for app session JWTs.
    When DEV_MODE=false, a non-empty JWT_SECRET (or CDEAA_JWT_SECRET) is required — raises HTTP 503, never RuntimeError.
    """
    s = _jwt_secret_from_env()
    if s:
        return s
    if os.getenv("DEV_MODE", "true").lower() == "true":
        return "cdeaas-dev-only-jwt-secret-not-for-production"
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="JWT configuration missing. Set JWT_SECRET in environment.",
    )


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
    Raises HTTPException 401 if signature was valid but token expired.
    Raises HTTPException 503 if server JWT config is missing (DEV_MODE=false, no secret).
    """
    raw = (token or "").strip()
    token = "".join(raw.split())
    if not token:
        return None
    try:
        secret = jwt_secret()
    except HTTPException:
        raise
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALG])
        _log.info("jwt_decode_ok", extra={"has_sub": bool((payload or {}).get("sub"))})
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        )
    except jwt.InvalidTokenError:
        _log.debug("app JWT decode: InvalidTokenError (not an app session token or bad signature)")
        return None
    except Exception as e:
        _log.debug("app JWT decode: unexpected %s", type(e).__name__)
        return None


def verify_session_token(token: str) -> Optional[Dict[str, Any]]:
    """Alias of try_decode_session_token (callable name expected by ops / tests)."""
    return try_decode_session_token(token)
