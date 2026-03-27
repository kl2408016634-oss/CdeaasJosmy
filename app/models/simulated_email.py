"""
Simulated Email Model (DEV MODE only)

In production, OTPs are sent via real email (SMTP/Firebase).
For development/demo, we store OTP "emails" in the database
so they can be viewed in the Email Inbox Simulator on the frontend.

This demonstrates the two-step verification flow without needing
a real email server -- the user must check a SEPARATE inbox page
to get the OTP (simulating checking their real email).
"""

from sqlalchemy import Column, String, Boolean, DateTime, Text
from sqlalchemy.sql import func
from app.database import Base


class SimulatedEmail(Base):
    __tablename__ = "simulated_emails"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), nullable=False, index=True)
    recipient_email = Column(String(255), nullable=False)
    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())
