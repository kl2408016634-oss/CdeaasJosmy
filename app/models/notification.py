"""
Notification Model

Security Design Notes (for viva):
- Notifications inform users about access request status changes
- No file content, encryption keys, or sensitive data is stored
- Only metadata: who, what action, which file (by name only)
- Read/unread tracking for badge counts
- This is a simple polling-based system (no WebSockets needed for FYP)
"""

from sqlalchemy import Column, String, DateTime, Text, Boolean
from sqlalchemy.sql import func
from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String(36), primary_key=True)  # UUID
    user_id = Column(String(36), nullable=False, index=True)  # Recipient
    type = Column(String(50), nullable=False)  # ACCESS_APPROVED, ACCESS_REJECTED, ACCESS_REQUESTED
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False, nullable=False)
    # Reference to the related entity (access_request_id, file_id, etc.)
    reference_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
