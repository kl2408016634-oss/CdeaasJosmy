"""
Reusable audit_log query fragments.

New canonical event types (FYP) plus legacy types so existing databases still aggregate correctly.
"""

from sqlalchemy import and_, or_

from app.models.audit_log import AuditLog


def login_success_clause():
    """Successful session start (after OTP), including legacy LOGIN rows."""
    return or_(
        AuditLog.event_type == "LOGIN_SUCCESS",
        and_(AuditLog.event_type == "LOGIN", AuditLog.description.contains("logged in")),
    )


def otp_fail_clause():
    return AuditLog.event_type.in_(["OTP_FAIL", "OTP_FAILED"])


def file_upload_clause():
    return AuditLog.event_type.in_(["FILE_UPLOAD", "UPLOAD"])


def file_download_clause():
    return AuditLog.event_type.in_(["FILE_DOWNLOAD", "ENCRYPTED_DOWNLOAD", "ACCESS_DOWNLOAD"])


