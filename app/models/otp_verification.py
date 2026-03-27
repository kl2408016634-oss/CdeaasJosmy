"""
OTP Verification Model

Security Design Notes:
- OTP codes are stored as SHA-256 hashes, NEVER in plaintext
  (If the database is compromised, OTPs cannot be recovered)
- Each OTP has an expiry time (default: 5 minutes)
- is_used flag prevents OTP replay attacks (anti-replay)
- action_type ties OTP to a specific sensitive action
- file_id is set for file-related actions (decrypt, access_approve, schedule_delete, force_delete, file_delete)
- login_token is used only for login flow (single-use, no auth yet)
"""

from sqlalchemy import Column, String, DateTime, Boolean, ForeignKey
from sqlalchemy.sql import func
from app.database import Base

# Step-up authentication: which action this OTP authorizes
OTP_ACTION_DECRYPT = "decrypt"
OTP_ACTION_LOGIN = "login"
OTP_ACTION_ACCESS_APPROVE = "access_approve"
OTP_ACTION_SCHEDULE_DELETE = "schedule_delete"
OTP_ACTION_FORCE_DELETE = "force_delete"
OTP_ACTION_FILE_DELETE = "file_delete"
OTP_ACTION_REVOKE_ACCESS = "revoke_access"
OTP_ACTION_SUSPEND_USER = "suspend_user"
OTP_ACTION_ROLE_CHANGE = "role_change"


class OTPVerification(Base):
    __tablename__ = "otp_verifications"

    id = Column(String(36), primary_key=True)  # UUID
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    file_id = Column(String(36), ForeignKey("encrypted_files.id"), nullable=True)  # null for login / admin user actions
    resource_id = Column(String(36), nullable=True, index=True)  # target user id for suspend/role; no FK

    # Step-up action: decrypt | login | access_approve | schedule_delete | force_delete | file_delete | revoke_access | suspend_user | role_change
    action_type = Column(String(32), nullable=False, default=OTP_ACTION_DECRYPT, index=True)

    # OTP is hashed with SHA-256 before storage (hashed record only)
    otp_hash = Column(String(64), nullable=False)

    # For login flow only: single-use token returned to client; lookup by this to verify (no Bearer yet)
    login_token = Column(String(64), unique=True, nullable=True, index=True)

    created_at = Column(DateTime, server_default=func.now())
    expires_at = Column(DateTime, nullable=False)
    is_used = Column(Boolean, default=False)
