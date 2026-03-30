"""
User Activity Routes

Provides user-scoped security activity data for the dashboard.
Users can only see their own activity -- never other users' data.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel, Field
from typing import List, Optional, Literal
from datetime import datetime

from app.database import get_db
from app.auth.firebase_auth import get_current_user
from app.models.user import User
from app.models.audit_log import AuditLog
from app.models.encrypted_file import EncryptedFile
from app.models.access_request import AccessRequest
from app.audit.logger import log_event
from app.request_ip import client_ip

router = APIRouter()


class ActivityItem(BaseModel):
    event_type: str
    description: str
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UserStats(BaseModel):
    total_files: int
    total_encryptions: int
    total_decryptions: int
    total_otp_verified: int
    failed_otp_attempts: int


class ClientDecryptCompleteBody(BaseModel):
    """Client-side decryption finished in the browser; creates an audit trail (no file content sent)."""
    file_id: str
    context: Literal["owner", "shared"] = Field(
        "owner",
        description="Informational: owner decrypt vs approved shared-file decrypt",
    )


@router.post("/client-decrypt-complete")
def log_client_decrypt_complete(
    body: ClientDecryptCompleteBody,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Record that the current user completed local decryption after OTP + password.
    Server never receives plaintext; this is for accountability in audit logs only.
    """
    file = db.query(EncryptedFile).filter(EncryptedFile.id == body.file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    authorized = file.user_id == current_user.id
    if not authorized:
        ar = (
            db.query(AccessRequest)
            .filter(
                AccessRequest.file_id == body.file_id,
                AccessRequest.requester_id == current_user.id,
                AccessRequest.status == "APPROVED",
            )
            .first()
        )
        if ar and (ar.expiry_time is None or datetime.utcnow() <= ar.expiry_time):
            authorized = True

    if not authorized:
        raise HTTPException(
            status_code=403,
            detail="Not authorized to record decryption for this file.",
        )

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="CLIENT_DECRYPT_COMPLETE",
        description=f"Client-side decryption completed ({body.context}): {file.original_filename}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{body.file_id}", "context": "{body.context}"}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )
    return {"message": "Recorded", "event": "CLIENT_DECRYPT_COMPLETE"}


@router.get("/recent", response_model=List[ActivityItem])
def get_recent_activity(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get recent security activity for the current user only."""
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == current_user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(20)
        .all()
    )
    return logs


@router.get("/stats", response_model=UserStats)
def get_user_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get security statistics for the current user."""
    total_files = (
        db.query(func.count(EncryptedFile.id))
        .filter(EncryptedFile.user_id == current_user.id)
        .scalar()
    )

    def count_events(*event_types):
        return (
            db.query(func.count(AuditLog.id))
            .filter(
                AuditLog.user_id == current_user.id,
                AuditLog.event_type.in_(event_types),
            )
            .scalar()
        )

    return UserStats(
        total_files=total_files,
        total_encryptions=count_events("FILE_UPLOAD", "UPLOAD") or 0,
        total_decryptions=count_events("FILE_DOWNLOAD", "ENCRYPTED_DOWNLOAD") or 0,
        total_otp_verified=count_events("OTP_SUCCESS", "OTP_VERIFIED") or 0,
        failed_otp_attempts=count_events("OTP_FAIL", "OTP_FAILED") or 0,
    )
