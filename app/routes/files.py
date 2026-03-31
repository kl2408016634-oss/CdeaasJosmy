"""
Encrypted File Routes

Security Design Notes:
- POST /upload accepts ONLY pre-encrypted files from the client
- The backend NEVER sees plaintext file content
- File metadata (name, size, hash, IV) is stored in MySQL
- The encrypted blob is stored in Firebase Cloud Storage
- GET /files returns metadata only, never file content
- Decryption is handled client-side after OTP verification

Why client-side encryption matters (for viva):
- Even if the server is compromised, file contents remain encrypted
- The server operator (us) cannot read user files
- This is a zero-knowledge architecture for file content
"""

from fastapi import APIRouter, Depends, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
import uuid
import hashlib

from app.database import get_db
from app.auth.firebase_auth import get_current_user
from app.models.user import User
from app.models.encrypted_file import EncryptedFile
from app.models.access_request import AccessRequest
from app.models.otp_verification import OTPVerification
from app.audit.logger import log_event
from app.request_ip import client_ip
from app.routes.otp import verify_otp_completed
from app.models.otp_verification import OTP_ACTION_DECRYPT
from app import s3_http
from app.services import s3_service

router = APIRouter()


class FileMetadataResponse(BaseModel):
    """
    Schema for encrypted file metadata returned to frontend.
    Note: No file content or decryption keys are ever included.
    """
    id: str
    original_filename: str
    file_size: int
    encryption_algorithm: str
    iv: str
    file_hash: str
    salt: Optional[str] = None
    security_level: str = "enhanced"
    pbkdf2_iterations: int = 100000
    uploaded_at: Optional[datetime] = None
    scheduled_delete_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UploadResponse(BaseModel):
    """Schema for upload confirmation."""
    message: str
    file_id: str
    file_hash: str


@router.post("/upload", response_model=UploadResponse)
async def upload_encrypted_file(
    request: Request,
    file: UploadFile = File(...),
    original_filename: str = Form(...),
    iv: str = Form(...),
    file_hash: str = Form(...),
    security_level: str = Form("enhanced"),
    encryption_algorithm: str = Form("AES-256-GCM"),
    pbkdf2_iterations: int = Form(100000),
    salt: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload a pre-encrypted file.

    Security flow:
    1. Client encrypts file locally using AES-256-GCM
    2. Client sends encrypted blob + metadata (IV, hash) to this endpoint
    3. Backend verifies the hash matches the uploaded blob (integrity check)
    4. Encrypted blob is stored in Firebase Cloud Storage
    5. Metadata is stored in MySQL

    CRITICAL: The backend never has access to the encryption key.
    The file arrives already encrypted. We store it as-is.

    The IV (Initialization Vector) is stored alongside metadata because:
    - IV is required for AES-GCM decryption
    - IV is NOT secret (it just needs to be unique per encryption)
    - Storing IV with metadata allows the client to retrieve it for decryption
    """
    # Read the encrypted file content
    encrypted_content = await file.read()

    # Verify integrity: hash the received blob and compare with provided hash
    # This ensures the encrypted file was not corrupted during upload
    computed_hash = hashlib.sha256(encrypted_content).hexdigest()
    if computed_hash != file_hash:
        raise HTTPException(
            status_code=400,
            detail="File integrity check failed. Hash mismatch.",
        )

    # Generate a unique storage path for the encrypted blob
    file_id = str(uuid.uuid4())
    storage_path = f"encrypted_files/{current_user.id}/{file_id}"

    # Save encrypted blob to AWS S3 (object key = storage_path in DB)
    s3_http.upload_encrypted_blob(encrypted_content, storage_path)

    # Validate security level
    valid_levels = {"standard", "enhanced", "maximum"}
    if security_level not in valid_levels:
        security_level = "enhanced"

    # Save metadata to database
    encrypted_file = EncryptedFile(
        id=file_id,
        user_id=current_user.id,
        original_filename=original_filename,
        encrypted_filename=f"{file_id}.enc",
        file_size=len(encrypted_content),
        storage_path=storage_path,
        encryption_algorithm=encryption_algorithm,
        iv=iv,
        file_hash=file_hash,
        salt=salt,
        security_level=security_level,
        pbkdf2_iterations=pbkdf2_iterations,
    )
    db.add(encrypted_file)
    # No intermediate commit — log_event() commits file record + audit entry
    # atomically in a single transaction (1 fsync instead of 2).

    # Audit log: file upload event
    log_event(
        db=db,
        user_id=current_user.id,
        event_type="FILE_UPLOAD",
        description=f"Encrypted file uploaded: {original_filename} ({len(encrypted_content)} bytes, {encryption_algorithm})",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}", "size": {len(encrypted_content)}, "algorithm": "{encryption_algorithm}", "security_level": "{security_level}", "pbkdf2_iterations": {pbkdf2_iterations}}}',
        resource=original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    return UploadResponse(
        message="Encrypted file uploaded successfully",
        file_id=file_id,
        file_hash=file_hash,
    )


@router.get("/list", response_model=List[FileMetadataResponse])
def list_encrypted_files(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    List all encrypted files belonging to the current user.

    Security: Users can only see their own files.
    Returns metadata only - never file content or encryption keys.
    """
    files = (
        db.query(EncryptedFile)
        .filter(EncryptedFile.user_id == current_user.id)
        .order_by(EncryptedFile.uploaded_at.desc())
        .all()
    )
    return files


@router.get("/{file_id}", response_model=FileMetadataResponse)
def get_file_metadata(
    file_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get metadata for a specific encrypted file.

    Security: User can only access their own file metadata.
    """
    file = (
        db.query(EncryptedFile)
        .filter(EncryptedFile.id == file_id, EncryptedFile.user_id == current_user.id)
        .first()
    )
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    return file


@router.get("/{file_id}/download")
def download_encrypted_file(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Download an encrypted file blob.

    Security:
    - User can only download their own files
    - The downloaded file is STILL ENCRYPTED (AES-256-GCM)
    - Client must decrypt it locally using their password
    - This endpoint should only be called AFTER OTP verification
    - The backend returns the encrypted blob as-is, never decrypted

    (for viva) Server-side OTP enforcement:
    - Previously, only the frontend enforced the OTP-before-download flow
    - This was a security gap: an attacker could bypass the UI and call
      GET /files/{file_id}/download directly (e.g., via curl/Postman)
    - Now the backend independently verifies that a valid OTP verification
      record exists for this user+file within the last 10 minutes
    - If no valid record is found, the download is BLOCKED with 403
    - This is defense-in-depth: frontend + backend both enforce OTP
    """
    file = (
        db.query(EncryptedFile)
        .filter(EncryptedFile.id == file_id, EncryptedFile.user_id == current_user.id)
        .first()
    )
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    # (for viva) Server-side OTP verification check.
    # This closes the security gap where the download endpoint could be
    # called directly without completing OTP verification first.
    otp_ok = verify_otp_completed(db, current_user.id, file_id, OTP_ACTION_DECRYPT)
    if not otp_ok:
        raise HTTPException(
            status_code=403,
            detail="OTP verification required before download. Please verify your OTP first.",
        )

    # Read encrypted blob from S3
    try:
        encrypted_content = s3_http.download_encrypted_blob(file.storage_path)
    except s3_service.StorageObjectNotFound:
        raise HTTPException(status_code=404, detail="Encrypted file blob not found on storage")

    # Audit log: encrypted blob download (client will decrypt locally — server never sees plaintext)
    log_event(
        db=db,
        user_id=current_user.id,
        event_type="FILE_DOWNLOAD",
        description=f"Encrypted blob downloaded: {file.original_filename}",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}"}}',
        resource=file.original_filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    # Return the encrypted blob -- client will decrypt locally
    return Response(
        content=encrypted_content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{file.encrypted_filename}"'},
    )


@router.delete("/{file_id}")
def delete_encrypted_file(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Delete an encrypted file (metadata + blob).

    Security (refined policy):
    - User can only delete their own files (enforced by query).
    - No OTP required for delete (auth sufficient; deletion only removes encrypted blob, no plaintext/key exposure).
    - Deletion is audit-logged. Zero-knowledge preserved.
    """
    file = (
        db.query(EncryptedFile)
        .filter(EncryptedFile.id == file_id, EncryptedFile.user_id == current_user.id)
        .first()
    )
    if not file:
        raise HTTPException(status_code=404, detail="File not found")

    is_owner = file.user_id == current_user.id

    if not is_owner:
        raise HTTPException(status_code=403, detail="Only the file owner can delete this file.")

    filename = file.original_filename

    # Delete encrypted blob from S3
    s3_http.delete_encrypted_blob(file.storage_path)

    # Remove dependent rows first to avoid FK integrity errors on file delete.
    db.query(AccessRequest).filter(AccessRequest.file_id == file_id).delete(synchronize_session=False)
    db.query(OTPVerification).filter(OTPVerification.file_id == file_id).delete(synchronize_session=False)

    db.delete(file)

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="FILE_DELETE",
        description="User deleted own encrypted file",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}"}}',
        resource=filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
        actor_email=current_user.email,
    )

    return {"message": "File deleted successfully"}


@router.post("/{file_id}/cancel-scheduled-delete")
def cancel_own_scheduled_delete(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Cancel the current user's own scheduled file deletion. No OTP required (owner only; policy).
    """
    file = (
        db.query(EncryptedFile)
        .filter(EncryptedFile.id == file_id, EncryptedFile.user_id == current_user.id)
        .first()
    )
    if not file:
        raise HTTPException(status_code=404, detail="File not found")
    if not file.scheduled_delete_at:
        raise HTTPException(status_code=400, detail="File is not scheduled for deletion")

    filename = file.original_filename
    file.scheduled_delete_at = None
    file.delete_reason = None
    file.scheduled_by = None

    log_event(
        db=db,
        user_id=current_user.id,
        event_type="FILE_SCHEDULED_DELETE_CANCELLED",
        description="User cancelled own scheduled deletion",
        ip_address=client_ip(request),
        details=f'{{"file_id": "{file_id}"}}',
        resource=filename,
        outcome="SUCCESS",
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Scheduled deletion cancelled"}
