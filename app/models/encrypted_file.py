"""
Encrypted File Metadata Model

Security Design Notes:
- This table stores METADATA ONLY, never file content
- The actual encrypted blob is stored in Firebase Cloud Storage
- storage_path points to the encrypted blob location in cloud storage
- iv (Initialization Vector) is stored for AES-256-GCM decryption
  (IV is not secret, but must be unique per encryption operation)
- The encryption key is NEVER stored on the server
- file_hash stores a SHA-256 hash of the encrypted blob for integrity verification
"""

from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Text
from sqlalchemy.sql import func
from app.database import Base


class EncryptedFile(Base):
    __tablename__ = "encrypted_files"

    id = Column(String(36), primary_key=True)  # UUID
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    original_filename = Column(String(255), nullable=False)
    encrypted_filename = Column(String(255), nullable=False)
    file_size = Column(Integer, nullable=False)  # Size in bytes
    storage_path = Column(String(500), nullable=False)  # Firebase Cloud Storage path
    encryption_algorithm = Column(String(50), default="AES-256-GCM", nullable=False)

    # IV is needed for decryption but is NOT secret
    # It must be unique per encryption operation to ensure semantic security
    iv = Column(String(64), nullable=False)

    # SHA-256 hash of the encrypted file for integrity verification
    file_hash = Column(String(64), nullable=False)

    # PBKDF2 salt used during key derivation (hex string, 32 chars = 16 bytes)
    # Salt is NOT secret (same principle as IV) — it's needed for decryption
    # Stored server-side so files can be decrypted from any device/browser
    salt = Column(String(64), nullable=True)  # nullable for backward compatibility

    # Security level chosen by user: standard, enhanced, maximum
    security_level = Column(String(20), default="enhanced", nullable=False)

    # PBKDF2 iterations used for key derivation (stored for decryption reference)
    pbkdf2_iterations = Column(Integer, default=100000, nullable=False)

    uploaded_at = Column(DateTime, server_default=func.now())

    # ── Admin-initiated scheduled deletion fields ─────────────────
    # (for viva) Grace period deletion gives file owners time to respond
    # before their data is permanently removed.  This is a CDEaaS best
    # practice: the admin (service provider) can flag files for deletion
    # but the owner is notified and has a grace period to download/backup.
    # Admin CANNOT decrypt or access file content — only schedule deletion.
    scheduled_delete_at = Column(DateTime, nullable=True)   # When the file will be deleted
    delete_reason = Column(Text, nullable=True)             # Admin's reason for deletion
    scheduled_by = Column(String(255), nullable=True)       # Admin email who scheduled
