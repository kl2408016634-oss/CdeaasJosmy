"""
Audit Log Model

Security Design Notes:
- This table is APPEND-ONLY by application design
  (no UPDATE or DELETE operations are ever performed on this table)
- Every security-relevant event is logged: login, upload, decrypt attempt,
  OTP generation, OTP verification, admin access
- ip_address is logged for forensic purposes
- details field stores additional context as a JSON-compatible string
- Admins can view logs but cannot modify or delete them
"""

from sqlalchemy import Column, String, DateTime, Text
from sqlalchemy.sql import func
from app.database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String(36), primary_key=True)  # UUID
    user_id = Column(String(36), nullable=False, index=True)
    event_type = Column(String(50), nullable=False, index=True)
    # details JSON may include actor_id, actor_email, action, outcome, recorded_at,
    # target_user_id, target_email (plus nested actor/target for compatibility).
    # Event types: LOGIN, LOGOUT, REGISTER, UPLOAD, ENCRYPTED_DOWNLOAD,
    #   OTP_GENERATED, OTP_VERIFIED, OTP_FAILED, OTP_RATE_LIMITED,
    #   ACCESS_REQUEST, ACCESS_APPROVED, ACCESS_REJECTED, ACCESS_REVOKED, ACCESS_DOWNLOAD,
    #   USER_SUSPENDED, USER_ACTIVATED,
    #   FILE_DELETE_SCHEDULED, FILE_DELETE_CANCELED, FILE_DELETE_EXECUTED,
    #   SECURITY_ALERT_CREATED, SECURITY_ALERT_REVIEWED, SECURITY_ALERT_RESOLVED,
    #   ADMIN_ACCESS, ADMIN_SCHEDULE_DELETE, ADMIN_CANCEL_DELETE, ADMIN_FORCE_DELETE,
    #   ADMIN_ACCESS_APPROVE, ADMIN_ACCESS_REVOKE, ADMIN_ACCESS_EXTEND,
    #   ADMIN_USER_SUSPEND, ADMIN_USER_ACTIVATE, ADMIN_USER_ROLE, AUDIT_EXPORT
    description = Column(Text, nullable=False)
    ip_address = Column(String(45), nullable=True)  # IPv4 or IPv6
    details = Column(Text, nullable=True)  # Additional context (JSON string)
    created_at = Column(DateTime, server_default=func.now())
