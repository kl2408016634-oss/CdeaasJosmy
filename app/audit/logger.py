"""
Audit Logger

Security Design Notes:
- This module provides a single function to create audit log entries
- Audit logs are APPEND-ONLY: we only ever INSERT, never UPDATE or DELETE
- Every security-relevant action must call log_event()
- This creates a tamper-evident trail for forensic analysis
- In a production system, you might also write to an external SIEM

Event types used in this system (FINAL, must match):

═══ User Events ═══
- LOGIN: User authenticated successfully (after OTP step-up)
- LOGOUT: User explicitly logged out (session boundary)
- REGISTER: New user account created
- UPLOAD: User uploaded an encrypted file
- ENCRYPTED_DOWNLOAD: User downloaded encrypted blob (client decrypts locally)
- CLIENT_DECRYPT_COMPLETE: User reported successful local decryption (plaintext saved on device; server never saw content)

═══ OTP Events ═══
- OTP_GENERATED: OTP was created and sent to user
- OTP_VERIFIED: OTP was successfully verified
- OTP_FAILED: OTP verification failed (wrong code or expired)
- OTP_RATE_LIMITED: OTP request/verify blocked due to rate limiting

═══ Access Events ═══
- ACCESS_REQUEST: User requested access to another's file
- ACCESS_APPROVED: File access request approved (owner or admin)
- ACCESS_REJECTED: File access request rejected
- ACCESS_REVOKED: File access revoked (admin governance)
- ACCESS_DOWNLOAD: User downloaded a shared file (encrypted blob)

═══ Canonical Governance Events ═══
- USER_SUSPENDED: User account suspended
- USER_ACTIVATED: User account re-activated
- FILE_DELETE_SCHEDULED: File scheduled for deletion (grace period)
- FILE_DELETE_CANCELED: Scheduled deletion cancelled
- FILE_DELETE_EXECUTED: File permanently deleted (user or admin)

═══ Security Alert Events ═══
- SECURITY_ALERT_CREATED: New security alert created
- SECURITY_ALERT_REVIEWED: Admin reviewed a security alert
- SECURITY_ALERT_RESOLVED: Admin resolved/closed a security alert

═══ Admin Action Events ═══
- ADMIN_ACCESS: Admin accessed dashboard (once per session)
- ADMIN_SCHEDULE_DELETE: Admin scheduled a file for deletion
- ADMIN_CANCEL_DELETE: Admin cancelled a scheduled deletion
- ADMIN_FORCE_DELETE: Admin permanently deleted a file
- ADMIN_ACCESS_APPROVE: Admin approved a sharing request
- ADMIN_ACCESS_REVOKE: Admin revoked previously approved access
- ADMIN_ACCESS_EXTEND: Admin extended expiry for approved access
- ADMIN_USER_SUSPEND: Admin suspended a user
- ADMIN_USER_ACTIVATE: Admin activated a suspended user
- ADMIN_USER_ROLE: Admin changed user role
- AUDIT_EXPORT: Admin exported audit logs as CSV

═══ Strict Audit Order ═══
LOGIN → ADMIN_ACCESS → (admin actions...) → LOGOUT
"""

import uuid
import json
from sqlalchemy.orm import Session
from app.models.audit_log import AuditLog


def log_event(
    db: Session,
    user_id: str,
    event_type: str,
    description: str,
    ip_address: str = None,
    details: str = None,
    resource: str = None,
    outcome: str = "SUCCESS",
    user_agent: str = None,
):
    """
    Create an append-only audit log entry.

    This function is called throughout the application whenever a
    security-relevant event occurs. The log cannot be modified after creation.

    Args:
        db: Database session
        user_id: ID of the user who triggered the event
        event_type: Category of event (LOGIN, UPLOAD, ENCRYPTED_DOWNLOAD, etc.)
        description: Human-readable description of what happened
        ip_address: Client IP address for forensic purposes
        details: Optional JSON string with additional context
        resource: The resource affected (file name, endpoint, etc.)
        outcome: SUCCESS, FAILED, or FLAGGED
        user_agent: The client's User-Agent header
    """
    # Build a rich details JSON that includes resource, outcome, and user_agent
    detail_obj = {}
    if details:
        try:
            detail_obj = json.loads(details)
        except (json.JSONDecodeError, TypeError):
            detail_obj = {"raw": details}
    if resource:
        detail_obj["resource"] = resource
    if outcome:
        detail_obj["outcome"] = outcome
    if user_agent:
        detail_obj["user_agent"] = user_agent

    audit_entry = AuditLog(
        id=str(uuid.uuid4()),
        user_id=user_id,
        event_type=event_type,
        description=description,
        ip_address=ip_address,
        details=json.dumps(detail_obj) if detail_obj else None,
    )
    db.add(audit_entry)
    db.commit()
