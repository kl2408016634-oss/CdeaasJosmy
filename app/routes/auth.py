"""
Authentication Routes

Security Design Notes:
- /register creates a user with a hashed password (bcrypt)
- /login uses email OTP then JWT; /register returns JWT
- Every login/register is audit-logged with IP address for forensic tracking
- Passwords are NEVER stored in plaintext — only bcrypt hashes
"""

from fastapi import APIRouter, Depends, Request, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
import logging
import uuid
import secrets

_log_auth = logging.getLogger(__name__)

import bcrypt as _bcrypt


def _hash_password(password: str) -> str:
    """Hash a password using bcrypt. Returns the hash as a string."""
    return _bcrypt.hashpw(password.encode("utf-8"), _bcrypt.gensalt()).decode("utf-8")


def _verify_password(password: str, hashed: str) -> bool:
    """Verify a password against a bcrypt hash."""
    return _bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))

from app.database import get_db
from app.auth.firebase_auth import get_current_user
from app.models.user import User
from app.models.otp_verification import OTPVerification, OTP_ACTION_LOGIN
from app.audit.logger import log_event
from app.request_ip import client_ip
from app.routes.otp import (
    generate_otp,
    hash_otp,
    OTP_EXPIRY_MINUTES,
    OTP_LOCKOUT_MINUTES,
    check_otp_rate_limit,
)
from app.services.email_service import send_otp_email, send_plain_email, is_smtp_configured, OtpEmailSendError
from app.auth.session_jwt import create_session_token

router = APIRouter()


def _email_user_failed_password_attempt(email: str, ip: Optional[str]):
    """Optional user-visible alert on wrong password (uses same transport as OTP)."""
    if not is_smtp_configured():
        return
    try:
        ok = send_plain_email(
            email,
            "CDEaaS Security — failed sign-in attempt",
            (
                "Someone entered an incorrect password for your CDEaaS account.\n\n"
                f"When (UTC): {datetime.utcnow().isoformat()}Z\n"
                f"IP address: {ip or 'unknown'}\n\n"
                "If this was not you, change your password and contact your administrator.\n"
            ),
        )
        if not ok:
            _log_auth.warning("Failed-login notice not accepted by provider (recipient=%s)", email)
    except Exception as e:
        _log_auth.warning("Failed-login notice exception (recipient=%s): %s", email, e, exc_info=True)


class RegisterRequest(BaseModel):
    """Schema for user registration with password."""
    email: str
    password: str
    display_name: str = None


class LoginRequest(BaseModel):
    """Schema for user login with password."""
    email: str
    password: str


class VerifyLoginRequest(BaseModel):
    """Schema for login step-up: OTP verification after password."""
    login_token: str
    otp_code: str


class AuthResponse(BaseModel):
    """Schema for auth response (login/register)."""
    token: str
    user: dict


class UserResponse(BaseModel):
    """Schema for user data returned to frontend."""
    id: str
    email: str
    display_name: Optional[str] = None
    role: str
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


@router.post("/register")
def register_user(
    request_data: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Register a new user with email and password.

    Flow:
    1. User enters email, password, display name on frontend
    2. Backend hashes the password with bcrypt
    3. Creates a local user record with 'user' role
    4. Returns a signed session JWT + user data

    Security: Default role is always 'user'. Admin role is assigned
    manually in the database (not through any API endpoint).
    """
    # Check if user already exists
    existing = db.query(User).filter(User.email == request_data.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in instead.",
        )

    # Validate password strength
    if len(request_data.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters.",
        )

    # Hash password with bcrypt
    hashed = _hash_password(request_data.password)
    mock_uid = "mock-uid-" + request_data.email.replace("@", "").replace(".", "")

    new_user = User(
        id=str(uuid.uuid4()),
        firebase_uid=mock_uid,
        email=request_data.email,
        display_name=request_data.display_name,
        password_hash=hashed,
        role="user",  # Default role — admin is assigned manually in DB
    )
    db.add(new_user)
    db.flush()          # write to DB (populates server defaults) without fsync
    db.refresh(new_user)

    # Audit log: new user registration (commits user + audit entry atomically)
    log_event(
        db=db,
        user_id=new_user.id,
        event_type="REGISTER",
        description=f"New user registered: {new_user.email}",
        ip_address=client_ip(request),
        resource="/auth/register",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=new_user.email,
    )

    token = create_session_token(new_user)

    return {
        "token": token,
        "user": {
            "id": new_user.id,
            "email": new_user.email,
            "display_name": new_user.display_name,
            "role": new_user.role,
            "created_at": new_user.created_at.isoformat() if new_user.created_at else None,
        },
    }


@router.get("/login")
def login_get_help():
    """
    Browsers open URLs with GET. Login is POST-only; this avoids a confusing 404.
    """
    return {
        "message": "Use POST /auth/login with JSON body: email, password.",
        "example": {"email": "you@example.com", "password": "..."},
        "after_password_ok": "Response may include step otp_required and login_token; then POST /auth/verify-login.",
        "health": "GET /health",
    }


@router.post("/login")
def login_user(
    request_data: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Login with email and password.

    Flow:
    1. Find user by email
    2. Verify password against stored bcrypt hash
    3. Email OTP step-up, then JWT session token after verify-login
    4. Return 401 on failure

    Security: Password is verified using bcrypt (constant-time comparison).
    """
    user = db.query(User).filter(User.email == request_data.email).first()

    if not user:
        # Audit log: failed login (unknown email)
        log_event(
            db=db,
            user_id="unknown",
            event_type="LOGIN_FAIL",
            description=f"Login failed — account not found: {request_data.email}",
            ip_address=client_ip(request),
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            target_email=request_data.email,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account not found. Please sign up first.",
        )

    # Suspended users cannot login
    if getattr(user, "is_suspended", False):
        log_event(
            db=db,
            user_id=user.id,
            event_type="LOGIN_FAIL",
            description=f"Login blocked — account suspended: {user.email}",
            ip_address=client_ip(request),
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            actor_email=user.email,
            target_user_id=user.id,
            target_email=user.email,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account suspended. Please contact the administrator.",
        )

    # Deleted (soft-deleted) users cannot login
    if getattr(user, "deleted_at", None) is not None:
        log_event(
            db=db,
            user_id=user.id,
            event_type="LOGIN_FAIL",
            description=f"Login blocked — account deleted: {user.email}",
            ip_address=client_ip(request),
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            actor_email=user.email,
            target_user_id=user.id,
            target_email=user.email,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account has been deleted. Please contact the administrator.",
        )

    if not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account has no password set. Please contact the administrator.",
        )

    if not _verify_password(request_data.password, user.password_hash):
        # Audit log: failed login (wrong password)
        log_event(
            db=db,
            user_id=user.id,
            event_type="LOGIN_FAIL",
            description=f"Login failed — invalid password for: {user.email}",
            ip_address=client_ip(request),
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            actor_email=user.email,
            target_user_id=user.id,
            target_email=user.email,
        )
        _email_user_failed_password_attempt(user.email, client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password. Please try again.",
        )

    # Step-up: OTP required for login. Rate limit before generating OTP.
    if check_otp_rate_limit(db, user.id):
        log_event(
            db=db,
            user_id=user.id,
            event_type="OTP_RATE_LIMITED",
            description=f"Login OTP blocked: user {user.email} exceeded failed attempts",
            ip_address=client_ip(request),
            resource="/auth/login",
            outcome="BLOCKED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Please wait {OTP_LOCKOUT_MINUTES} minutes.",
        )

    if not is_smtp_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Login verification email is not configured. Set RESEND_API_KEY or "
                "SMTP_EMAIL (or SMTP_USER) with SMTP_PASSWORD on the server."
            ),
        )

    otp_code = generate_otp()
    otp_hashed = hash_otp(otp_code)
    login_token = secrets.token_hex(32)

    try:
        send_otp_email(
            recipient_email=user.email,
            otp_code=otp_code,
            filename="Login",
            expires_minutes=OTP_EXPIRY_MINUTES,
        )
    except OtpEmailSendError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e)
            or "Could not send verification email. Check server logs and email provider settings.",
        )

    otp_record = OTPVerification(
        id=str(uuid.uuid4()),
        user_id=user.id,
        file_id=None,
        action_type=OTP_ACTION_LOGIN,
        otp_hash=otp_hashed,
        login_token=login_token,
        created_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(minutes=OTP_EXPIRY_MINUTES),
        is_used=False,
    )
    db.add(otp_record)

    # Audit: OTP generated for login (commits otp_record + audit)
    log_event(
        db=db,
        user_id=user.id,
        event_type="OTP_GENERATED",
        description="OTP generated for login",
        ip_address=client_ip(request),
        details='{"action": "login"}',
        resource="/auth/login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=user.email,
    )

    return {
        "step": "otp_required",
        "login_token": login_token,
        "expires_in_minutes": OTP_EXPIRY_MINUTES,
        "message": "A verification code was sent to your email. Check your inbox and spam folder.",
    }


@router.post("/verify-login")
def verify_login_otp(
    body: VerifyLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Complete login after password: verify OTP and return session token.

    Security: OTP is tied to user_id (via login_token), expires in 5 minutes,
    single-use (anti-replay), verified server-side. No Bearer token required
    (client only has login_token from previous login response).
    """
    rec = (
        db.query(OTPVerification)
        .filter(
            OTPVerification.login_token == body.login_token,
            OTPVerification.action_type == OTP_ACTION_LOGIN,
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")

    submitted_hash = hash_otp(body.otp_code)
    if rec.otp_hash != submitted_hash:
        log_event(
            db=db,
            user_id=rec.user_id,
            event_type="OTP_FAIL",
            description="Login OTP verification failed: invalid code",
            ip_address=client_ip(request),
            resource="/auth/verify-login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")
    if rec.is_used:
        raise HTTPException(status_code=400, detail="This code was already used.")
    if datetime.utcnow() > rec.expires_at:
        log_event(
            db=db,
            user_id=rec.user_id,
            event_type="OTP_FAIL",
            description="Login OTP verification failed: expired",
            ip_address=client_ip(request),
            resource="/auth/verify-login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(status_code=400, detail="Verification code has expired.")

    rec.is_used = True
    user = db.query(User).filter(User.id == rec.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.last_login = datetime.utcnow()

    log_event(
        db=db,
        user_id=user.id,
        event_type="OTP_SUCCESS",
        description="OTP verified for login",
        ip_address=client_ip(request),
        details='{"action": "login"}',
        resource="/auth/verify-login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=user.email,
    )
    actor_label = "Admin" if (user.role or "").lower() == "admin" else "User"
    log_event(
        db=db,
        user_id=user.id,
        event_type="LOGIN_SUCCESS",
        description=f"{actor_label} logged in: {user.email}",
        ip_address=client_ip(request),
        resource="/auth/login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=user.email,
    )

    token = create_session_token(user)
    return {
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
    }


@router.post("/logout")
def logout_user(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Explicit logout endpoint.

    Security requirements (for viva):
    - LOGOUT MUST be recorded by the backend, not frontend only
    - This creates an auditable session boundary: LOGIN → ... → LOGOUT
    - Without this, there's no way to determine session duration from audit logs
    - The admin session throttle cache is also cleared on logout

    Flow:
    1. Frontend calls POST /auth/logout before clearing local token
    2. Backend logs the LOGOUT event with IP for forensic record
    3. Frontend clears localStorage token
    """
    # Audit log: explicit logout
    log_event(
        db=db,
        user_id=current_user.id,
        event_type="LOGOUT",
        description=f"User logged out: {current_user.email}",
        ip_address=client_ip(request),
        resource="/auth/logout",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    # Clear admin session cache so next login gets a fresh ADMIN_ACCESS
    # Import here to avoid circular dependency
    from app.routes.admin import _admin_access_cache
    _admin_access_cache.pop(current_user.id, None)

    return {"message": "Logged out successfully"}


@router.get("/me", response_model=UserResponse)
def get_current_user_info(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get current authenticated user's profile.
    Used by the frontend to display user info and determine role-based UI.

    Security: Requires valid token.
    """
    return current_user
