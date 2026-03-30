"""
Optional platform-wide email to admins when OTP failure volume is high (24h rolling).
Throttled to avoid email storms.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.audit.query_filters import otp_fail_clause
from app.models.audit_log import AuditLog
from app.models.user import User
from app.services.email_service import is_smtp_configured, send_plain_email

_last_sent_at: datetime | None = None
_COOLDOWN = timedelta(hours=4)
_FAIL_THRESHOLD = 25  # total OTP_FAIL + legacy OTP_FAILED in 24h

_log = logging.getLogger(__name__)


def maybe_email_admins_on_otp_spike(db: Session) -> None:
    global _last_sent_at
    now = datetime.utcnow()
    if _last_sent_at and (now - _last_sent_at) < _COOLDOWN:
        return
    if not is_smtp_configured():
        return

    n = (
        db.query(func.count(AuditLog.id))
        .filter(otp_fail_clause())
        .filter(AuditLog.created_at >= now - timedelta(hours=24))
        .scalar()
    ) or 0
    if n < _FAIL_THRESHOLD:
        return

    admins = [
        row[0]
        for row in db.query(User.email)
        .filter(User.role == "admin", User.deleted_at.is_(None))
        .all()
        if row[0]
    ]
    if not admins:
        return

    body = (
        f"CDEaaS detected elevated OTP failure volume.\n\n"
        f"Failed OTP attempts (last 24h, all users): {n}\n"
        f"Threshold: {_FAIL_THRESHOLD}\n\n"
        f"Review Security Alerts and Audit Logs in the admin dashboard.\n"
    )
    for email in admins:
        try:
            if not send_plain_email(email, "CDEaaS Admin — elevated OTP failures", body):
                _log.warning("OTP spike admin email not accepted (recipient=%s)", email)
        except Exception as e:
            _log.warning("OTP spike admin email exception (recipient=%s): %s", email, e, exc_info=True)
    _last_sent_at = now
