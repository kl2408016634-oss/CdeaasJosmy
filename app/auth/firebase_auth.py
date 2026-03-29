"""
Firebase Authentication Module

Security Design Notes:
- All API requests (except health check) require a valid Firebase ID token
- Token is passed in the Authorization header as a Bearer token
- firebase_admin verifies the token signature, expiry, and issuer
- After verification, we extract the user's Firebase UID and load their
  role from our database (Firebase doesn't manage our app roles)
- Admin role check is a separate dependency for admin-only endpoints

How Firebase Auth works (for viva):
1. User logs in via Firebase on the frontend
2. Firebase returns an ID token (JWT)
3. Frontend sends this token with every API request
4. Backend verifies the token using Firebase Admin SDK
5. If valid, request proceeds; if not, 401 Unauthorized
"""

from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
import json
import os

from app.database import get_db
from app.models.user import User
from app.auth.session_jwt import try_decode_session_token, normalize_bearer_token

# DEV_MODE: When True, skip Firebase token verification and use mock auth
# Set to False in production when Firebase credentials are configured
DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"

# Initialize Firebase Admin SDK only in production mode
firebase_auth_module = None
if not DEV_MODE:
    import firebase_admin
    from firebase_admin import auth as firebase_auth_module, credentials
    cred_raw = os.getenv("FIREBASE_CREDENTIALS", "firebase-credentials.json")
    if not firebase_admin._apps:
        try:
            if cred_raw.strip().startswith("{"):
                cred = credentials.Certificate(json.loads(cred_raw))
            else:
                cred = credentials.Certificate(cred_raw)
            firebase_admin.initialize_app(cred)
        except Exception:
            print("WARNING: Firebase credentials not found.")
else:
    print("DEV MODE: Firebase auth is mocked. Set DEV_MODE=false for production.")

# auto_error=False: enforce Bearer in this dependency so responses stay 401 + WWW-Authenticate (not HTTPBearer's early reject).
bearer_scheme = HTTPBearer(auto_error=False)


def _www_bearer() -> dict:
    return {"WWW-Authenticate": "Bearer"}


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    Dependency: Extracts and verifies the Firebase ID token from the request.
    Returns the authenticated User object from our database.

    Security flow:
    1. Extract Bearer token from Authorization header
    2. Verify token with Firebase Admin SDK (checks signature, expiry, issuer)
    3. Look up user in our database by Firebase UID
    4. Return user object for use in route handlers

    In DEV_MODE: Skips Firebase verification and looks up user by token prefix.
    """
    if not credentials:
        token = ""
    elif (credentials.scheme or "").lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication scheme.",
            headers=_www_bearer(),
        )
    else:
        token = normalize_bearer_token(credentials.credentials or "")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers=_www_bearer(),
        )

    payload = try_decode_session_token(token)
    if payload is not None:
        uid_val = payload.get("sub")
        uid_str = str(uid_val).strip() if uid_val is not None else ""
        if not uid_str:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid session.",
            )
        user = db.query(User).filter(User.id == uid_str).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found. Please sign in again.",
            )
        return user

    if DEV_MODE:
        # Development mode: extract email from mock token
        # Token format: "mock-firebase-token-<email>-<timestamp>"

        # Extract email from token
        email = None
        parts = token.replace("mock-firebase-token-", "").rsplit("-", 1)
        if len(parts) >= 1 and "@" in parts[0]:
            email = parts[0]

        if not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token. Please login again.",
            )

        # Find user by email
        user = db.query(User).filter(User.email == email).first()

        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found. Please sign up first.",
            )

        return user

    # Production mode: verify Firebase ID token
    try:
        decoded_token = firebase_auth_module.verify_id_token(token)
        firebase_uid = decoded_token["uid"]
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Firebase token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Look up user in our database
    user = db.query(User).filter(User.firebase_uid == firebase_uid).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not registered in system",
        )

    return user


async def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Dependency: Ensures the current user has admin role.
    Used on admin-only endpoints (audit logs, security alerts, etc.)

    Security note: Admins can VIEW data but NEVER decrypt files.
    This is enforced by not providing any decryption endpoint for admins.
    """
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user
