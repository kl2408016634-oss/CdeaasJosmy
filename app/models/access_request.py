"""
Access Request Model

Security Design Notes (for viva):
- This table tracks access requests between users for encrypted files
- It does NOT store or share encryption keys — zero-knowledge is maintained
- Even after APPROVED status, the file owner must still decrypt on their own device
- The backend only tracks authorization state, never decrypts
- Time-limited access (expiry_time) implements the principle of least privilege
- All status changes are audit-logged for accountability

Why this is secure:
- No encryption keys are stored, shared, or transmitted
- Approval only means "the owner acknowledges the request"
- Actual decryption still requires: owner's password + OTP verification
- The requester can view metadata but NEVER the encrypted blob or plaintext
"""

from sqlalchemy import Column, String, DateTime, Text, ForeignKey
from sqlalchemy.sql import func
from app.database import Base


class AccessRequest(Base):
    __tablename__ = "access_requests"

    # Primary key
    id = Column(String(36), primary_key=True)  # UUID

    # Which file is being requested
    file_id = Column(String(36), ForeignKey("encrypted_files.id"), nullable=False, index=True)

    # Who owns the file (redundant with file.user_id but avoids joins for quick lookups)
    owner_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)

    # Who is requesting access
    requester_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)

    # PENDING → APPROVED or REJECTED
    status = Column(String(20), default="PENDING", nullable=False, index=True)

    # Optional reason from the requester
    reason = Column(Text, nullable=True)

    # When approved access expires (NULL if not yet approved)
    expiry_time = Column(DateTime, nullable=True)

    # Who approved this request (owner/admin) for UI/audit attribution
    approved_by_id = Column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    approved_by_email = Column(String(255), nullable=True)
    approved_by_role = Column(String(20), nullable=True)  # owner | admin

    # Timestamps
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
