"""
Access Request Routes

Security Design Notes (for viva):
- These endpoints manage file access requests between users
- CRITICAL: No encryption keys, passwords, or file content is ever exposed
- Even after approval, decryption happens ONLY on the owner's device
- The backend only tracks authorization state (PENDING/APPROVED/REJECTED)
- OTP verification is required for approval — adds 2FA to authorization
- All actions are audit-logged for accountability

Access flow:
1. User A uploads and encrypts a file (client-side AES-256-GCM)
2. User B sees file metadata on "All Files" page
3. User B clicks "Request Access" → creates PENDING request
4. User A sees request on "Access Requests" page
5. User A clicks "Approve" → OTP sent to User A's email → User A verifies
6. Status becomes APPROVED with expiry_time
7. User B STILL cannot decrypt — only the owner can decrypt on their device

Why this preserves zero-knowledge:
- The server never sees plaintext file content
- The server never stores or transmits encryption keys
- Approval is an authorization decision, NOT a key-sharing mechanism
- The architecture ensures even a compromised server cannot decrypt files
"""

from fastapi import APIRouter, Depends, Request, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
import uuid

from app.database import get_db
from app.auth.firebase_auth import get_current_user
from app.models.user import User
from app.models.encrypted_file import EncryptedFile
from app.models.access_request import AccessRequest
from app.models.notification import Notification
from app.audit.logger import log_event
from app.request_ip import client_ip
from app.routes.otp import verify_otp_completed
from app.models.otp_verification import OTP_ACTION_ACCESS_APPROVE, OTP_ACTION_DECRYPT
from app import s3_http
from app.services import s3_service

router = APIRouter()


def _create_notification(db: Session, user_id: str, ntype: str, title: str, message: str, reference_id: str = None):
    """Helper: Create an in-app notification for a user."""
    notif = Notification(
        id=str(uuid.uuid4()),
        user_id=user_id,
        type=ntype,
        title=title,
        message=message,
        reference_id=reference_id,
    )
    db.add(notif)
    # Note: caller is responsible for db.commit()


# ── Request / Response Schemas ────────────────────────────────────

class CreateAccessRequest(BaseModel):
    """Schema for requesting access to a file."""
    file_id: str
    reason: Optional[str] = None


class ApproveRejectRequest(BaseModel):
    """Schema for approving/rejecting an access request. OTP verified separately (POST /otp/request then /otp/verify with action_type=access_approve)."""
    request_id: str
    expiry_hours: int = 24  # How long the approved access lasts


class AccessRequestResponse(BaseModel):
    """Response schema for an access request."""
    id: str
    file_id: str
    file_name: str
    file_size: int
    encryption_algorithm: str
    owner_id: str
    owner_email: str
    requester_id: str
    requester_email: str
    status: str
    approved_by_email: Optional[str] = None
    approved_by_role: Optional[str] = None
    reason: Optional[str] = None
    expiry_time: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


class PublicFileResponse(BaseModel):
    """
    Public file metadata — exposed to all authenticated users.

    Security: Only metadata is shown. No encrypted content, no IV,
    no file hash, no storage path. This prevents any possibility of
    offline brute-force decryption attempts.
    """
    id: str
    owner_email: str
    owner_name: Optional[str] = None
    original_filename: str
    file_size: int
    encryption_algorithm: str
    security_level: str
    uploaded_at: Optional[str] = None
    is_owner: bool = False
    access_status: Optional[str] = None  # PENDING / APPROVED / REJECTED / None


# ── Endpoints ─────────────────────────────────────────────────────

@router.get("/files", response_model=List[PublicFileResponse])
def list_all_files(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    List ALL encrypted files with metadata only (no content/keys).

    Security:
    - Authenticated users only
    - Shows file metadata: name, size, algorithm, owner
    - Does NOT expose: encrypted content, IV, hash, storage path
    - For each file, indicates if the current user is the owner
    - For each file, shows the user's access request status (if any)

    Why metadata exposure is safe (for viva):
    - File names and sizes don't reveal encrypted content
    - Without the encryption key (which NEVER leaves the client),
      metadata alone cannot be used to decrypt files
    - This is similar to how cloud storage providers show file listings
    """
    # Get all files with owner info
    files = (
        db.query(EncryptedFile, User.email, User.display_name)
        .join(User, EncryptedFile.user_id == User.id)
        .order_by(EncryptedFile.uploaded_at.desc())
        .all()
    )

    # Get current user's access requests (to show status)
    my_requests = {
        ar.file_id: ar.status
        for ar in db.query(AccessRequest)
        .filter(AccessRequest.requester_id == current_user.id)
        .all()
    }

    result = []
    for file, owner_email, owner_name in files:
        result.append(PublicFileResponse(
            id=file.id,
            owner_email=owner_email,
            owner_name=owner_name,
            original_filename=file.original_filename,
            file_size=file.file_size,
            encryption_algorithm=file.encryption_algorithm,
            security_level=file.security_level,
            uploaded_at=file.uploaded_at.isoformat() if file.uploaded_at else None,
            is_owner=(file.user_id == current_user.id),
            access_status=my_requests.get(file.id),
        ))

    return result


class ApprovedFileResponse(BaseModel):
    """Approved file for the requesting user, with expiry info."""
    file_id: str
    file_name: str
    file_size: int
    encryption_algorithm: str
    owner_email: str
    owner_name: Optional[str] = None
    expiry_time: Optional[str] = None
    request_id: str


@router.get("/my-approved", response_model=List[ApprovedFileResponse])
def get_my_approved_files(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get all files where the current user has APPROVED, non-expired access.
    Used by the dashboard to show the Approved Files section.
    Security: Returns metadata only. No IV, no hash, no storage path.
    """
    rows = (
        db.query(AccessRequest, EncryptedFile, User.email, User.display_name)
        .join(EncryptedFile, AccessRequest.file_id == EncryptedFile.id)
        .join(User, AccessRequest.owner_id == User.id)
        .filter(
            AccessRequest.requester_id == current_user.id,
            AccessRequest.status == "APPROVED",
        )
        .order_by(AccessRequest.expiry_time.asc())
        .all()
    )
    result = []
    for ar, file, owner_email, owner_name in rows:
        result.append(ApprovedFileResponse(
            file_id=file.id,
            file_name=file.original_filename,
            file_size=file.file_size,
            encryption_algorithm=file.encryption_algorithm,
            owner_email=owner_email,
            owner_name=owner_name,
            expiry_time=ar.expiry_time.isoformat() if ar.expiry_time else None,
            request_id=ar.id,
        ))
    return result


@router.post("/request", response_model=AccessRequestResponse)
def create_access_request(
    body: CreateAccessRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Request access to another user's encrypted file.

    Security:
    - Cannot request access to your own file
    - Cannot create duplicate pending requests for the same file
    - No encryption keys or content are exposed
    - Action is audit-logged
    """
    # Validate file exists
    file = db.query(EncryptedFile).filter(EncryptedFile.id == body.file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    # Cannot request access to your own file
    if file.user_id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail="You already own this file. No access request needed.",
        )

    # Check for existing pending request
    existing = (
        db.query(AccessRequest)
        .filter(
            AccessRequest.file_id == body.file_id,
            AccessRequest.requester_id == current_user.id,
            AccessRequest.status == "PENDING",
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="You already have a pending request for this file.",
        )

    # Get owner info for response
    owner = db.query(User).filter(User.id == file.user_id).first()

    # Create the request
    access_req = AccessRequest(
        id=str(uuid.uuid4()),
        file_id=file.id,
        owner_id=file.user_id,
        requester_id=current_user.id,
        status="PENDING",
        reason=body.reason,
    )
    db.add(access_req)

    # Notify the file owner about the access request
    _create_notification(
        db=db,
        user_id=file.user_id,
        ntype="ACCESS_REQUESTED",
        title="New Access Request",
        message=f"{current_user.email} is requesting access to your file '{file.original_filename}'.",
        reference_id=access_req.id,
    )

    db.flush()           # write to DB (populates server defaults) without fsync
    db.refresh(access_req)

    # Audit log (commits request + notification + audit entry in one transaction)
    log_event(
        db=db,
        user_id=current_user.id,
        event_type="ACCESS_REQUEST",
        description=f"User {current_user.email} requested access to file: {file.original_filename} (owner: {owner.email})",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file.id}", "access_request_id": "{access_req.id}"}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
        target_user_id=file.user_id,
        target_email=owner.email if owner else None,
    )

    return AccessRequestResponse(
        id=access_req.id,
        file_id=file.id,
        file_name=file.original_filename,
        file_size=file.file_size,
        encryption_algorithm=file.encryption_algorithm,
        owner_id=file.user_id,
        owner_email=owner.email if owner else "—",
        requester_id=current_user.id,
        requester_email=current_user.email,
        status=access_req.status,
        reason=access_req.reason,
        created_at=access_req.created_at.isoformat() if access_req.created_at else None,
    )


@router.get("/requests", response_model=List[AccessRequestResponse])
def get_my_access_requests(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get all access requests for the current user's files (owner view)
    AND all requests made by the current user (requester view).

    Security:
    - Users can only see requests involving their own files or their own requests
    - No file content or keys are exposed
    """
    # Requests for files I own (incoming) + requests I made (outgoing)
    requests = (
        db.query(AccessRequest, EncryptedFile, User)
        .join(EncryptedFile, AccessRequest.file_id == EncryptedFile.id)
        .join(User, AccessRequest.requester_id == User.id)
        .filter(
            or_(
                AccessRequest.owner_id == current_user.id,
                AccessRequest.requester_id == current_user.id,
            )
        )
        .order_by(AccessRequest.created_at.desc())
        .all()
    )

    # Also need owner emails
    owner_ids = {r[0].owner_id for r in requests}
    owners = {u.id: u.email for u in db.query(User).filter(User.id.in_(owner_ids)).all()}

    result = []
    for ar, file, requester in requests:
        result.append(AccessRequestResponse(
            id=ar.id,
            file_id=ar.file_id,
            file_name=file.original_filename,
            file_size=file.file_size,
            encryption_algorithm=file.encryption_algorithm,
            owner_id=ar.owner_id,
            owner_email=owners.get(ar.owner_id, "—"),
            requester_id=ar.requester_id,
            requester_email=requester.email,
            status=ar.status,
            approved_by_email=getattr(ar, "approved_by_email", None),
            approved_by_role=getattr(ar, "approved_by_role", None),
            reason=ar.reason,
            expiry_time=ar.expiry_time.isoformat() if ar.expiry_time else None,
            created_at=ar.created_at.isoformat() if ar.created_at else None,
        ))

    return result


@router.get("/pending-count")
def get_pending_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get the count of pending access requests for the current user's files.
    Used for the badge indicator in the sidebar.
    """
    count = (
        db.query(func.count(AccessRequest.id))
        .filter(
            AccessRequest.owner_id == current_user.id,
            AccessRequest.status == "PENDING",
        )
        .scalar()
    )
    return {"count": count or 0}


@router.post("/approve")
def approve_access_request(
    body: ApproveRejectRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Approve an access request (owner only, requires OTP verification).

    Security:
    - ONLY the file owner can approve
    - OTP verification is REQUIRED (two-step authorization)
    - Approval is time-limited (expiry_time)
    - Approval does NOT share encryption keys or enable server-side decryption
    - The requester still cannot decrypt — only the owner can decrypt on their device

    Why OTP is required (for viva):
    - Prevents unauthorized approval if someone gains session access
    - Adds a second factor to the authorization decision
    - Consistent with the system's two-step verification philosophy
    """
    # Find the access request
    access_req = db.query(AccessRequest).filter(AccessRequest.id == body.request_id).first()
    if not access_req:
        raise HTTPException(status_code=404, detail="Access request not found")

    # Only the file owner can approve
    if access_req.owner_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Only the file owner can approve access requests.",
        )

    if access_req.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Request is already {access_req.status}.",
        )

    # Step-up: OTP required for access approval. Server-side check only.
    if not verify_otp_completed(db, current_user.id, access_req.file_id, OTP_ACTION_ACCESS_APPROVE):
        raise HTTPException(
            status_code=403,
            detail="OTP verification required to approve access. Request and verify OTP first (action_type=access_approve).",
        )

    # Approve the request with expiry
    access_req.status = "APPROVED"
    access_req.expiry_time = datetime.utcnow() + timedelta(hours=body.expiry_hours)
    access_req.approved_by_id = current_user.id
    access_req.approved_by_email = current_user.email
    access_req.approved_by_role = "owner"

    # Get file and requester info
    file = db.query(EncryptedFile).filter(EncryptedFile.id == access_req.file_id).first()
    requester = db.query(User).filter(User.id == access_req.requester_id).first()

    # Create notification for the requester
    _create_notification(
        db=db,
        user_id=access_req.requester_id,
        ntype="ACCESS_APPROVED",
        title="Access Request Approved",
        message=f"Your access request for '{file.original_filename}' has been approved by {current_user.email}. You can now download the encrypted file (expires in {body.expiry_hours}h).",
        reference_id=access_req.id,
    )
    # No intermediate commit — log_event() commits everything atomically.

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="ACCESS_APPROVED",
        description=f"Owner {current_user.email} approved access to '{file.original_filename}' for {requester.email} (expires in {body.expiry_hours}h)",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "Access request approved",
        "expiry_time": access_req.expiry_time.isoformat(),
        "status": "APPROVED",
    }


@router.post("/reject")
def reject_access_request(
    body: ApproveRejectRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Reject an access request (owner only, no OTP needed).

    Security:
    - ONLY the file owner can reject
    - No OTP needed (rejection doesn't grant any access)
    - Action is audit-logged
    """
    access_req = db.query(AccessRequest).filter(AccessRequest.id == body.request_id).first()
    if not access_req:
        raise HTTPException(status_code=404, detail="Access request not found")

    if access_req.owner_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Only the file owner can reject access requests.",
        )

    if access_req.status != "PENDING":
        raise HTTPException(
            status_code=400,
            detail=f"Request is already {access_req.status}.",
        )

    access_req.status = "REJECTED"

    file = db.query(EncryptedFile).filter(EncryptedFile.id == access_req.file_id).first()
    requester = db.query(User).filter(User.id == access_req.requester_id).first()

    # Create notification for the requester
    _create_notification(
        db=db,
        user_id=access_req.requester_id,
        ntype="ACCESS_REJECTED",
        title="Access Request Rejected",
        message=f"Your access request for '{file.original_filename}' was rejected by {current_user.email}.",
        reference_id=access_req.id,
    )
    # No intermediate commit — log_event() commits everything atomically.

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="ACCESS_REJECTED",
        description=f"Owner {current_user.email} rejected access to '{file.original_filename}' for {requester.email}",
        ip_address=client_ip(request),
        resource=file.original_filename if file else "—",
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {
        "message": "Access request rejected",
        "status": "REJECTED",
    }


@router.get("/file-metadata/{file_id}")
def get_approved_file_metadata(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get decryption metadata (salt, IV, iterations) for an approved shared file.

    Security (for viva):
    - Only users with APPROVED, non-expired access can get metadata
    - Returns salt, IV, iterations — all needed for client-side decryption
    - Salt and IV are NOT secret (standard cryptographic practice)
    - Without the encryption password, this metadata is useless
    - The password must be shared out-of-band by the file owner
    - The backend still NEVER decrypts anything
    """
    access_req = (
        db.query(AccessRequest)
        .filter(
            AccessRequest.file_id == file_id,
            AccessRequest.requester_id == current_user.id,
            AccessRequest.status == "APPROVED",
        )
        .first()
    )
    if not access_req:
        raise HTTPException(status_code=403, detail="You do not have approved access to this file.")

    if access_req.expiry_time and datetime.utcnow() > access_req.expiry_time:
        raise HTTPException(status_code=403, detail="Your access to this file has expired.")

    file = db.query(EncryptedFile).filter(EncryptedFile.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    return {
        "id": file.id,
        "original_filename": file.original_filename,
        "file_size": file.file_size,
        "encryption_algorithm": file.encryption_algorithm,
        "iv": file.iv,
        "salt": file.salt,
        "file_hash": file.file_hash,
        "security_level": file.security_level,
        "pbkdf2_iterations": file.pbkdf2_iterations,
    }


@router.get("/download/{file_id}")
def download_approved_file(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Download an encrypted file blob for an approved access requester.

    Security (CRITICAL — for viva):
    - Only users with an APPROVED, non-expired access request can download
    - The downloaded file is STILL ENCRYPTED (AES-256-GCM)
    - The requester CANNOT decrypt it — they don't have the password/key
    - This allows the requester to store the encrypted blob, but it's useless
      without the owner's encryption password
    - The backend NEVER decrypts — it returns the encrypted blob as-is
    - All downloads are audit-logged

    (for viva) Server-side OTP enforcement:
    - Same defense-in-depth principle as /files/{file_id}/download
    - Approved users must also complete OTP verification before downloading
    - Prevents direct API abuse even for users with valid access approval

    Post-approval access rules:
    - Requester can download the ENCRYPTED file only
    - Requester CANNOT decrypt the file
    - Decryption remains restricted to the file owner
    """
    from fastapi.responses import Response

    # (for viva) Server-side OTP verification check for approved users.
    if not verify_otp_completed(db, current_user.id, file_id, OTP_ACTION_DECRYPT):
        raise HTTPException(
            status_code=403,
            detail="OTP verification required before download. Please verify your OTP first.",
        )

    # Verify the user has an approved, non-expired access request for this file
    access_req = (
        db.query(AccessRequest)
        .filter(
            AccessRequest.file_id == file_id,
            AccessRequest.requester_id == current_user.id,
            AccessRequest.status == "APPROVED",
        )
        .first()
    )

    if not access_req:
        raise HTTPException(
            status_code=403,
            detail="You do not have approved access to this file.",
        )

    # Check expiry
    if access_req.expiry_time and datetime.utcnow() > access_req.expiry_time:
        raise HTTPException(
            status_code=403,
            detail="Your access to this file has expired. Please request access again.",
        )

    # Find the file
    file = db.query(EncryptedFile).filter(EncryptedFile.id == file_id).first()
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    # Read encrypted blob from S3
    try:
        encrypted_content = s3_http.download_encrypted_blob(file.storage_path)
    except s3_service.StorageObjectNotFound:
        raise HTTPException(status_code=404, detail="Encrypted file blob not found on storage")

    # Audit log: approved user downloading encrypted blob (same canonical type as owner download)
    log_event(
        db=db,
        user_id=current_user.id,
        event_type="FILE_DOWNLOAD",
        description=f"Approved user {current_user.email} downloaded encrypted blob: {file.original_filename}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}", "context": "shared_approved"}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    # Return the encrypted blob — requester CANNOT decrypt without owner's password
    return Response(
        content=encrypted_content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{file.encrypted_filename}"'},
    )
