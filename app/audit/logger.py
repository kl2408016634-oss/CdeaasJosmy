"""
Audit Logger

Security Design Notes:
- This module provides a single function to create audit log entries
- Audit logs are APPEND-ONLY: we only ever INSERT, never UPDATE or DELETE
- Every security-relevant action must call log_event()
- This creates a tamper-evident trail for forensic analysis

Canonical FYP event types (prefer these; legacy types remain queryable):
- LOGIN_SUCCESS, LOGIN_FAIL, OTP_SUCCESS, OTP_FAIL
- FILE_UPLOAD, FILE_DOWNLOAD, FILE_DELETE, ACCESS_REQUEST, DELETE_USER
- Plus historical names (LOGIN, UPLOAD, OTP_VERIFIED, OTP_FAILED, etc.) in older rows

details JSON (extend-only): actor_id, actor_email, action, outcome, recorded_at,
target_user_id, target_email when applicable; nested actor/target kept for compatibility.
Strict session order: LOGIN_SUCCESS → ADMIN_ACCESS (admin) → LOGOUT
"""

import uuid
import json
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session
from app.models.audit_log import AuditLog


def log_event(
    db: Session,
    user_id: str,
    event_type: str,
    description: str,
    ip_address: Optional[str] = None,
    details: str = None,
    resource: str = None,
    outcome: str = "SUCCESS",
    user_agent: str = None,
    actor_email: str = None,
    target_user_id: str = None,
    target_email: str = None,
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
        ip_address: Client IP when available; None if ASGI scope has no client (safe).
        details: Optional JSON string with additional context
        resource: The resource affected (file name, endpoint, etc.)
        outcome: SUCCESS, FAILED, or FLAGGED
        user_agent: The client's User-Agent header
        actor_email: Optional email for actor (stored in details.actor alongside user_id column)
        target_user_id: Affected user id (e.g. deleted account)
        target_email: Affected user email or label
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

    # Flat canonical fields (FYP / exports); DB column event_type is source of truth for action
    detail_obj["actor_id"] = user_id
    if actor_email:
        detail_obj["actor_email"] = actor_email
    detail_obj["action"] = event_type
    detail_obj["recorded_at"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    if target_user_id:
        detail_obj["target_user_id"] = target_user_id
    if target_email:
        detail_obj["target_email"] = target_email

    actor_obj = {"user_id": user_id}
    if actor_email:
        actor_obj["email"] = actor_email
    detail_obj["actor"] = actor_obj
    if target_user_id or target_email:
        tgt = {}
        if target_user_id:
            tgt["user_id"] = target_user_id
        if target_email:
            tgt["email"] = target_email
        detail_obj["target"] = tgt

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
