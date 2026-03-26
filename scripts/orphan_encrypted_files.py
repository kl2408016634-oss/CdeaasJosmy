"""
Find (and optionally remove) encrypted_files rows whose S3 blob is missing.

Default: dry-run only (prints orphaned metadata). Users/accounts are never touched.

Delete order respects FKs:
  otp_verifications (file_id) -> access_requests (file_id) ->
  notifications (reference_id = file_id) -> encrypted_files

Usage (from backend folder, venv active):
  python scripts/orphan_encrypted_files.py
  python scripts/orphan_encrypted_files.py --execute

Backup the database before using --execute.
"""

from __future__ import annotations

import argparse
import os
import sys

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

os.chdir(_BACKEND_ROOT)

try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(_BACKEND_ROOT, ".env"))
except ImportError:
    print("Install: pip install python-dotenv")
    sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Orphan encrypted_files vs S3 (dry-run by default)")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually delete dependent rows and encrypted_files (after DB backup!)",
    )
    parser.add_argument("--limit", type=int, default=0, help="Max files to scan (0 = all)")
    args = parser.parse_args()

    from sqlalchemy.orm import Session

    from app.database import SessionLocal
    from app.models.access_request import AccessRequest
    from app.models.encrypted_file import EncryptedFile
    from app.models.notification import Notification
    from app.models.otp_verification import OTPVerification
    from app.services import s3_service

    db: Session = SessionLocal()
    try:
        q = db.query(EncryptedFile).order_by(EncryptedFile.uploaded_at.desc())
        if args.limit > 0:
            q = q.limit(args.limit)
        rows = q.all()

        missing: list[EncryptedFile] = []
        for ef in rows:
            try:
                if not s3_service.object_exists(ef.storage_path):
                    missing.append(ef)
            except Exception as e:
                print(f"ERROR checking S3 key={ef.storage_path!r} file_id={ef.id}: {e}")
                return 2

        if not missing:
            print("OK: no orphan encrypted_files found (all blobs exist in S3).")
            return 0

        print(f"Found {len(missing)} orphan record(s) (metadata without S3 object):\n")
        for ef in missing:
            print(f"  id={ef.id} path={ef.storage_path!r} name={ef.original_filename!r}")

        if not args.execute:
            print("\nDry-run only. Backup DB, review list, then run with --execute to remove.")
            return 0

        ids = [ef.id for ef in missing]
        deleted_otp = db.query(OTPVerification).filter(OTPVerification.file_id.in_(ids)).delete(
            synchronize_session=False
        )
        deleted_ar = db.query(AccessRequest).filter(AccessRequest.file_id.in_(ids)).delete(
            synchronize_session=False
        )
        deleted_notif = db.query(Notification).filter(Notification.reference_id.in_(ids)).delete(
            synchronize_session=False
        )
        deleted_ef = db.query(EncryptedFile).filter(EncryptedFile.id.in_(ids)).delete(
            synchronize_session=False
        )
        db.commit()
        print(
            f"\nEXECUTED: deleted otp_verifications={deleted_otp}, "
            f"access_requests={deleted_ar}, notifications={deleted_notif}, "
            f"encrypted_files={deleted_ef}"
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
