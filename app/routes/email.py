"""
Email Inbox Simulator Routes (DEV MODE)

Simulates an email inbox so the user can retrieve OTPs
without needing a real email server. In production, replace
with actual SMTP/Firebase email delivery.

Security Design Notes:
- Users can only see their own emails
- This simulates the SEPARATE channel (email) for OTP delivery
- OTP is never shown on the same page as the verification form
- User must navigate to a different page (inbox) to get the code
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

from app.database import get_db
from app.auth.firebase_auth import get_current_user
from app.models.user import User
from app.models.simulated_email import SimulatedEmail

router = APIRouter()


class EmailResponse(BaseModel):
    id: str
    subject: str
    body: str
    is_read: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UnreadCountResponse(BaseModel):
    count: int


@router.get("/inbox", response_model=List[EmailResponse])
def get_inbox(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all emails for the current user (most recent first)."""
    emails = (
        db.query(SimulatedEmail)
        .filter(SimulatedEmail.user_id == current_user.id)
        .order_by(SimulatedEmail.created_at.desc())
        .limit(20)
        .all()
    )
    return emails


@router.get("/unread-count", response_model=UnreadCountResponse)
def get_unread_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get count of unread emails (for notification badge)."""
    count = (
        db.query(SimulatedEmail)
        .filter(
            SimulatedEmail.user_id == current_user.id,
            SimulatedEmail.is_read == False,
        )
        .count()
    )
    return UnreadCountResponse(count=count)


@router.post("/{email_id}/read")
def mark_as_read(
    email_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark an email as read."""
    email = (
        db.query(SimulatedEmail)
        .filter(
            SimulatedEmail.id == email_id,
            SimulatedEmail.user_id == current_user.id,
        )
        .first()
    )
    if not email:
        raise HTTPException(status_code=404, detail="Email not found")
    email.is_read = True
    db.commit()
    return {"message": "Marked as read"}
