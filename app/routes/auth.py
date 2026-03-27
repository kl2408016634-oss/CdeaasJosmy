"""
Authentication Routes

Security Design Notes:
- /register creates a user with a hashed password (bcrypt)
- /login verifies email + password, returns a mock token for dev mode
- Every login/register is audit-logged with IP address for forensic tracking
- Passwords are NEVER stored in plaintext — only bcrypt hashes
"""

from fastapi import APIRouter, Depends, Request, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
import uuid
import time
import secrets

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
from app.routes.otp import (
    generate_otp,
    hash_otp,
    OTP_EXPIRY_MINUTES,
    OTP_LOCKOUT_MINUTES,
    check_otp_rate_limit,
)
from app.services.email_service import send_otp_email
from app.models.simulated_email import SimulatedEmail

router = APIRouter()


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
    4. Returns a mock token + user data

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
        ip_address=request.client.host,
        resource="/auth/register",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    # Generate a mock token (same format the frontend/firebase_auth.py expects)
    token = f"mock-firebase-token-{new_user.email}-{int(time.time())}"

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


@router.get("/login-sim-email")
def get_login_simulated_email(
    login_token: str = "",
    db: Session = Depends(get_db),
):
    """
    Pending login only: return the simulated inbox message for this OTP (no Bearer token).
    Anyone with the login_token from POST /auth/login can read it — same gate as /auth/verify-login.
    """
    if not login_token or len(login_token) < 16:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="login_token query parameter is required",
        )
    otp = (
        db.query(OTPVerification)
        .filter(
            OTPVerification.login_token == login_token,
            OTPVerification.is_used == False,
            OTPVerification.action_type == OTP_ACTION_LOGIN,
        )
        .first()
    )
    if not otp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid or unknown login session",
        )
    if otp.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Login session expired",
        )
    sim = (
        db.query(SimulatedEmail)
        .filter(
            SimulatedEmail.user_id == otp.user_id,
            SimulatedEmail.created_at >= otp.created_at - timedelta(seconds=10),
        )
        .order_by(SimulatedEmail.created_at.desc())
        .first()
    )
    if not sim:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No simulated message for this session yet",
        )
    return {"subject": sim.subject, "body": sim.body}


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
    3. Return mock token + user data on success
    4. Return 401 on failure

    Security: Password is verified using bcrypt (constant-time comparison).
    """
    user = db.query(User).filter(User.email == request_data.email).first()

    if not user:
        # Audit log: failed login (unknown email)
        log_event(
            db=db,
            user_id="unknown",
            event_type="LOGIN",
            description=f"Login failed — account not found: {request_data.email}",
            ip_address=request.client.host,
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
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
            event_type="LOGIN",
            description=f"Login blocked — account suspended: {user.email}",
            ip_address=request.client.host,
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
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
            event_type="LOGIN",
            description=f"Login blocked — account deleted: {user.email}",
            ip_address=request.client.host,
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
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
            event_type="LOGIN",
            description=f"Login failed — invalid password for: {user.email}",
            ip_address=request.client.host,
            resource="/auth/login",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
        )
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
            ip_address=request.client.host,
            resource="/auth/login",
            outcome="BLOCKED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Please wait {OTP_LOCKOUT_MINUTES} minutes.",
        )

    # Create OTP for login (tied to user_id, no file_id; 5 min expiry; hashed only)
    otp_code = generate_otp()
    otp_hashed = hash_otp(otp_code)
    login_token = secrets.token_hex(32)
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

    # Send OTP via email (real SMTP); false if not configured or send failed
    email_sent = send_otp_email(
        recipient_email=user.email,
        otp_code=otp_code,
        filename="Login",
        expires_minutes=OTP_EXPIRY_MINUTES,
    )

    # Also store in simulated inbox (in-app backup for demo)
    sim_email = SimulatedEmail(
        id=str(uuid.uuid4()),
        user_id=user.id,
        recipient_email=user.email,
        subject="CDEaaS Security - Your Verification Code",
        body=(
            f"Your one-time verification code is:\n\n"
            f"    {otp_code}\n\n"
            f"This code expires in {OTP_EXPIRY_MINUTES} minutes.\n"
            f"Action: Login\n\n"
            f"If you did not request this code, please ignore this email "
            f"and secure your account immediately."
        ),
    )
    db.add(sim_email)

    # Audit: OTP generated for login (commits otp_record + sim_email + audit)
    log_event(
        db=db,
        user_id=user.id,
        event_type="OTP_GENERATED",
        description="OTP generated for login",
        ip_address=request.client.host,
        details='{"action": "login"}',
        resource="/auth/login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    # Return step-up requirement; frontend shows OTP input and calls POST /auth/verify-login
    return {
        "step": "otp_required",
        "login_token": login_token,
        "expires_in_minutes": OTP_EXPIRY_MINUTES,
        "message": "Check your email for the verification code.",
        "email_sent": email_sent,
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
            event_type="OTP_FAILED",
            description="Login OTP verification failed: invalid code",
            ip_address=request.client.host,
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
            event_type="OTP_FAILED",
            description="Login OTP verification failed: expired",
            ip_address=request.client.host,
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
        event_type="OTP_VERIFIED",
        description="OTP verified for login",
        ip_address=request.client.host,
        details='{"action": "login"}',
        resource="/auth/verify-login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    actor_label = "Admin" if (user.role or "").lower() == "admin" else "User"
    log_event(
        db=db,
        user_id=user.id,
        event_type="LOGIN",
        description=f"{actor_label} logged in: {user.email}",
        ip_address=request.client.host,
        resource="/auth/login",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    token = f"mock-firebase-token-{user.email}-{int(time.time())}"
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
        ip_address=request.client.host,
        resource="/auth/logout",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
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
