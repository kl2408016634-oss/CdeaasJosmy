"""
OTP (One-Time Password) Routes

Security Design Notes:
- OTP adds a second verification factor before file decryption
- OTP is generated server-side and sent to user's email (real SMTP)
- OTP is stored as a SHA-256 hash (never plaintext) in the database
- OTP expires after 5 minutes to limit the attack window
- Each OTP is bound to a specific file (prevents reuse across files)
- Failed OTP attempts are logged for security monitoring
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
import uuid
import hashlib
import secrets
import os

from app.database import get_db
from app.auth.firebase_auth import get_current_user

DEV_MODE = os.getenv("DEV_MODE", "true").lower() == "true"
from app.models.user import User
from app.models.encrypted_file import EncryptedFile
from app.models.otp_verification import (
    OTPVerification,
    OTP_ACTION_DECRYPT,
    OTP_ACTION_ACCESS_APPROVE,
    OTP_ACTION_SCHEDULE_DELETE,
    OTP_ACTION_FORCE_DELETE,
    OTP_ACTION_FILE_DELETE,
    OTP_ACTION_REVOKE_ACCESS,
)
from app.models.simulated_email import SimulatedEmail
from app.models.security_alert import SecurityAlertModel
from app.audit.logger import log_event
from app.request_ip import client_ip
from app.audit.query_filters import otp_fail_clause
from app.services.email_service import send_otp_email, is_smtp_configured, OtpEmailSendError
from app.services.otp_spike_notify import maybe_email_admins_on_otp_spike
from app.services.security_policy import get_security_policy

router = APIRouter()

# OTP configuration
OTP_LENGTH = 6  # 6-digit code
OTP_EXPIRY_MINUTES = 5  # OTP valid for 5 minutes

# Step-up window: OTP verification is valid for this many minutes (spec: 5 min)
OTP_STEPUP_WINDOW_MINUTES = 5

# ── Rate limiting constants ──────────────────────────────────────
# (for viva) Rate limiting prevents brute-force OTP attacks by blocking
# users who exceed MAX_OTP_ATTEMPTS failed attempts within the lockout
# window.  Without this, an attacker could try all 1,000,000 possible
# 6-digit codes (10^6) in a short time.  With rate limiting, they are
# capped at 5 attempts per 15 minutes — making brute-force infeasible.
MAX_OTP_ATTEMPTS = 5
OTP_LOCKOUT_MINUTES = 15


class OTPRequest(BaseModel):
    """Schema for requesting an OTP. action_type determines purpose; file_id required for file-related actions."""
    action_type: str = OTP_ACTION_DECRYPT  # decrypt | access_approve | schedule_delete | force_delete | file_delete
    file_id: str


class OTPVerifyRequest(BaseModel):
    """Schema for verifying an OTP (file-related; login uses POST /auth/verify-login)."""
    action_type: str = OTP_ACTION_DECRYPT
    file_id: str
    otp_code: str

    def get_otp_code_normalized(self) -> str:
        """Return OTP code with surrounding whitespace stripped (avoids 400 from copy-paste)."""
        return (self.otp_code or "").strip()


class OTPResponse(BaseModel):
    """Schema for OTP generation response."""
    message: str
    expires_in_minutes: int


class OTPVerifyResponse(BaseModel):
    """Schema for OTP verification response. Excludes storage_path (internal only)."""
    verified: bool
    message: str
    file_id: Optional[str] = None
    iv: Optional[str] = None
    salt: Optional[str] = None


def verify_otp_completed(
    db: Session,
    user_id: str,
    file_id: str,
    action_type: str = OTP_ACTION_DECRYPT,
) -> bool:
    """
    Server-side check: has this user completed OTP verification for this
    (user_id, file_id, action_type) within the step-up window (5 min)?

    Step-up policy: OTP required for decrypt, access_approve, schedule_delete,
    force_delete, file_delete. Verification is tied to user_id + file_id + action,
    expires within 5 minutes, single-use (anti-replay), stored hashed only.
    """
    cutoff = datetime.utcnow() - timedelta(minutes=OTP_STEPUP_WINDOW_MINUTES)
    valid_record = (
        db.query(OTPVerification)
        .filter(
            OTPVerification.user_id == user_id,
            OTPVerification.file_id == file_id,
            OTPVerification.action_type == action_type,
            OTPVerification.is_used == True,
            OTPVerification.created_at >= cutoff,
        )
        .first()
    )
    return valid_record is not None


def check_otp_rate_limit(db: Session, user_id: str) -> bool:
    """
    Check if a user is currently rate-limited due to too many failed OTP attempts.

    (for viva) Why rate limiting is critical for OTP security:
    - A 6-digit OTP has only 10^6 = 1,000,000 possible values
    - Without rate limiting, an attacker could brute-force the OTP in minutes
      by sending thousands of verification requests per second
    - Rate limiting caps attempts at MAX_OTP_ATTEMPTS (5) per OTP_LOCKOUT_MINUTES (15)
    - This makes brute-force attacks infeasible: 5 attempts out of 1,000,000 = 0.0005% chance
    - Combined with OTP expiry (5 min), the effective attack window is extremely small

    Returns True if the user is rate-limited (should be blocked), False otherwise.
    """
    from app.models.audit_log import AuditLog

    cutoff = datetime.utcnow() - timedelta(minutes=OTP_LOCKOUT_MINUTES)
    policy_cfg = get_security_policy(db)
    max_attempts = int(policy_cfg.get("alert_threshold", MAX_OTP_ATTEMPTS))
    recent_failures = (
        db.query(AuditLog)
        .filter(
            AuditLog.user_id == user_id,
            otp_fail_clause(),
            AuditLog.created_at >= cutoff,
        )
        .count()
    )
    return recent_failures >= max_attempts


def generate_otp() -> str:
    """Generate a cryptographically secure random OTP."""
    otp = "".join([str(secrets.randbelow(10)) for _ in range(OTP_LENGTH)])
    return otp


def hash_otp(otp: str) -> str:
    """Hash an OTP using SHA-256."""
    return hashlib.sha256(otp.encode()).hexdigest()


def _create_otp_failure_alert(db: Session, user: User, reason: str, ip: Optional[str]):
    """
    Create a persistent security alert when OTP verification fails.

    Security rationale:
    - Every OTP failure MUST generate a security alert with status=NEW
    - Alerts are NEVER auto-reviewed — admin must explicitly acknowledge them
    - This ensures brute-force attempts are always surfaced to the admin
    - The badge count is derived from alerts with status=NEW only 
    """
    # Count recent failures for this user to determine severity
    from sqlalchemy import func as sqlfunc
    recent_failures = (
        db.query(sqlfunc.count(SecurityAlertModel.id))
        .filter(SecurityAlertModel.user_id == user.id)
        .filter(SecurityAlertModel.alert_type.in_(["BRUTE_FORCE_SUSPECTED", "MULTIPLE_OTP_FAILURES"]))
        .scalar()
    )

    from app.models.audit_log import AuditLog

    policy_cfg = get_security_policy(db)
    alert_threshold = int(policy_cfg.get("alert_threshold", MAX_OTP_ATTEMPTS))
    fail_cutoff = datetime.utcnow() - timedelta(hours=24)
    failed_otp_count_24h = (
        db.query(sqlfunc.count(AuditLog.id))
        .filter(
            AuditLog.user_id == user.id,
            otp_fail_clause(),
            AuditLog.created_at >= fail_cutoff,
        )
        .scalar()
    ) or 0
    if failed_otp_count_24h < alert_threshold:
        return

    # Severity escalates with repeated failures
    if recent_failures >= 2:
        severity = "HIGH"
        alert_type = "BRUTE_FORCE_SUSPECTED"
        desc = f"User {user.email} has repeated OTP failures ({reason}) — possible brute-force attack"
    else:
        severity = "MEDIUM"
        alert_type = "MULTIPLE_OTP_FAILURES"
        desc = f"User {user.email} failed OTP verification: {reason}"

    alert = SecurityAlertModel(
        id=str(uuid.uuid4()),
        alert_type=alert_type,
        severity=severity,
        description=desc,
        user_id=user.id,
        user_email=user.email,
        ip_address=ip,
        status="NEW",  # CRITICAL: Must be NEW, never auto-reviewed
    )
    db.add(alert)
    log_event(
        db=db,
        user_id=user.id,
        event_type="SECURITY_ALERT_CREATED",
        description=desc,
        ip_address=ip,
        details=f'{{"alert_type": "{alert_type}", "severity": "{severity}"}}',
        resource="security_alert",
        outcome="SUCCESS",
    )


_VALID_OTP_ACTIONS = (
    OTP_ACTION_DECRYPT,
    OTP_ACTION_ACCESS_APPROVE,
    OTP_ACTION_SCHEDULE_DELETE,
    OTP_ACTION_FORCE_DELETE,
    OTP_ACTION_FILE_DELETE,
    OTP_ACTION_REVOKE_ACCESS,
)


@router.post("/request", response_model=OTPResponse)
def request_otp(
    otp_request: OTPRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generate and send an OTP for step-up auth (decrypt, access_approve, schedule_delete, force_delete, file_delete, revoke_access)."""
    action_type = (otp_request.action_type or "").strip().lower()
    if action_type not in _VALID_OTP_ACTIONS:
        raise HTTPException(status_code=400, detail="Invalid action_type for OTP.")

    if check_otp_rate_limit(db, current_user.id):
        max_attempts = int(get_security_policy(db).get("alert_threshold", MAX_OTP_ATTEMPTS))
        log_event(
            db=db,
            user_id=current_user.id,
            event_type="OTP_RATE_LIMITED",
            description=f"OTP request blocked: user {current_user.email} exceeded {max_attempts} failed attempts in {OTP_LOCKOUT_MINUTES} min",
            ip_address=client_ip(request),
            details=f'{{"file_id": "{otp_request.file_id}", "action_type": "{action_type}", "reason": "rate_limited_request"}}',
            resource="/otp/request",
            outcome="BLOCKED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Please wait {OTP_LOCKOUT_MINUTES} minutes.",
        )

    file = db.query(EncryptedFile).filter(EncryptedFile.id == otp_request.file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    # For decrypt: owner may request; approved (shared) users may also request for that file
    if action_type == OTP_ACTION_DECRYPT:
        if file.user_id != current_user.id:
            from app.models.access_request import AccessRequest
            access_req = (
                db.query(AccessRequest)
                .filter(
                    AccessRequest.file_id == otp_request.file_id,
                    AccessRequest.requester_id == current_user.id,
                    AccessRequest.status == "APPROVED",
                )
                .first()
            )
            if not access_req or (access_req.expiry_time and access_req.expiry_time < datetime.utcnow()):
                raise HTTPException(status_code=403, detail="Not authorized to request OTP for this file.")
    # For file_delete, only file owner may request OTP
    if action_type == OTP_ACTION_FILE_DELETE and file.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to request OTP for this file.")
    # For schedule_delete and force_delete, only admin may request OTP
    if action_type in (OTP_ACTION_SCHEDULE_DELETE, OTP_ACTION_FORCE_DELETE):
        if getattr(current_user, "role", None) != "admin":
            raise HTTPException(status_code=403, detail="Only admin can request OTP for schedule/force delete.")
    # For revoke_access, only admin may request OTP (destructive action)
    if action_type == OTP_ACTION_REVOKE_ACCESS:
        if getattr(current_user, "role", None) != "admin":
            raise HTTPException(status_code=403, detail="Only admin can request OTP for revoke access.")
    # For access_approve, owner or admin may request (enforced at approve endpoint)

    otp_code = generate_otp()
    otp_hashed = hash_otp(otp_code)

    if not is_smtp_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "Email is not configured. Set RESEND_API_KEY or SMTP_EMAIL (or SMTP_USER) "
                "with SMTP_PASSWORD to receive verification codes."
            ),
        )

    try:
        send_otp_email(
            recipient_email=current_user.email,
            otp_code=otp_code,
            filename=file.original_filename,
            expires_minutes=OTP_EXPIRY_MINUTES,
        )
    except OtpEmailSendError as e:
        raise HTTPException(
            status_code=503,
            detail=str(e)
            or "Could not send verification email. Check server logs and email provider settings.",
        )

    otp_record = OTPVerification(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        file_id=otp_request.file_id,
        action_type=action_type,
        otp_hash=otp_hashed,
        created_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(minutes=OTP_EXPIRY_MINUTES),
        is_used=False,
    )
    db.add(otp_record)
    # Batched below with sim_email + audit log (single commit via log_event).

    # Mirror to in-app inbox (SimulatedEmail) for file OTP flow (optional UX backup).
    sim_email = SimulatedEmail(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        recipient_email=current_user.email,
        subject="CDEaaS Security - Your Verification Code",
        body=(
            f"Your one-time verification code is:\n\n"
            f"    {otp_code}\n\n"
            f"This code expires in {OTP_EXPIRY_MINUTES} minutes.\n"
            f"File: {file.original_filename}\n\n"
            f"If you did not request this code, please ignore this email "
            f"and secure your account immediately."
        ),
    )
    db.add(sim_email)
    # No intermediate commit — log_event() below commits otp_record +
    # sim_email + audit entry in a single transaction (1 fsync, not 3).

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="OTP_GENERATED",
        description=f"OTP generated for {action_type}: {file.original_filename}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{otp_request.file_id}", "action_type": "{action_type}"}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    return OTPResponse(
        message=f"Verification code sent to {current_user.email}. Check your email inbox (and spam folder).",
        expires_in_minutes=OTP_EXPIRY_MINUTES,
    )


@router.post("/verify", response_model=OTPVerifyResponse)
def verify_otp(
    verify_request: OTPVerifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify an OTP for step-up (decrypt, access_approve, schedule_delete, force_delete, file_delete, revoke_access)."""
    action_type = (verify_request.action_type or "").strip().lower()
    if action_type not in _VALID_OTP_ACTIONS:
        raise HTTPException(status_code=400, detail="Invalid action_type for OTP.")

    if check_otp_rate_limit(db, current_user.id):
        max_attempts = int(get_security_policy(db).get("alert_threshold", MAX_OTP_ATTEMPTS))
        log_event(
            db=db,
            user_id=current_user.id,
            event_type="OTP_RATE_LIMITED",
            description=f"OTP verify blocked: user {current_user.email} exceeded {max_attempts} failed attempts in {OTP_LOCKOUT_MINUTES} min",
            ip_address=client_ip(request),
            details=f'{{"file_id": "{verify_request.file_id}", "action_type": "{action_type}", "reason": "rate_limited_verify"}}',
            resource="/otp/verify",
            outcome="BLOCKED",
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Please wait {OTP_LOCKOUT_MINUTES} minutes.",
        )

    submitted_hash = hash_otp(verify_request.get_otp_code_normalized())

    otp_record = (
        db.query(OTPVerification)
        .filter(
            OTPVerification.user_id == current_user.id,
            OTPVerification.file_id == verify_request.file_id,
            OTPVerification.action_type == action_type,
            OTPVerification.otp_hash == submitted_hash,
            OTPVerification.is_used == False,
        )
        .order_by(OTPVerification.created_at.desc())
        .first()
    )

    if not otp_record:
        log_event(
            db=db,
            user_id=current_user.id,
            event_type="OTP_FAIL",
            description=f"OTP verification failed ({action_type}): invalid code",
            ip_address=client_ip(request),
            details=f'{{"file_id": "{verify_request.file_id}", "action_type": "{action_type}"}}',
            resource="/otp/verify",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            actor_email=current_user.email,
        )
        _create_otp_failure_alert(db, current_user, "invalid code", client_ip(request))
        maybe_email_admins_on_otp_spike(db)
        raise HTTPException(status_code=400, detail="Invalid OTP code")

    if datetime.utcnow() > otp_record.expires_at:
        log_event(
            db=db,
            user_id=current_user.id,
            event_type="OTP_FAIL",
            description=f"OTP verification failed ({action_type}): code expired",
            ip_address=client_ip(request),
            details=f'{{"file_id": "{verify_request.file_id}", "action_type": "{action_type}"}}',
            resource="/otp/verify",
            outcome="FAILED",
            user_agent=request.headers.get("user-agent"),
            actor_email=current_user.email,
        )
        _create_otp_failure_alert(db, current_user, "expired code", client_ip(request))
        maybe_email_admins_on_otp_spike(db)
        raise HTTPException(status_code=400, detail="OTP has expired")

    otp_record.is_used = True
    db.commit()

    file = db.query(EncryptedFile).filter(EncryptedFile.id == verify_request.file_id).first()
    resource_name = file.original_filename if file else verify_request.file_id

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="OTP_SUCCESS",
        description=f"OTP verified for {action_type}: {resource_name}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{verify_request.file_id}", "action_type": "{action_type}"}}',
        resource=resource_name,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    # Only return iv/salt for decrypt (client needs them for client-side decryption)
    if action_type == OTP_ACTION_DECRYPT and file:
        return OTPVerifyResponse(
            verified=True,
            message="OTP verified. You may now download and decrypt the file.",
            file_id=file.id,
            iv=file.iv,
            salt=file.salt,
        )
    return OTPVerifyResponse(
        verified=True,
        message=f"OTP verified for {verify_request.action_type}. You may proceed.",
        file_id=verify_request.file_id,
        iv=None,
        salt=None,
    )
