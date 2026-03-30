"""
Nuclear wipe: remove ALL encrypted file metadata and related rows, and delete
ALL S3 objects under the encrypted_files/ prefix.

Does NOT delete users, audit_logs, or security_alerts.

Default: dry-run (counts only). Use --execute after a database backup.

Usage (from backend folder, venv active):
  python scripts/wipe_all_encrypted_data.py
  python scripts/wipe_all_encrypted_data.py --execute

FK-safe DB order:
  notifications (reference_id in file ids or access_request ids)
  -> otp_verifications (any row with file_id set)
  -> access_requests
  -> encrypted_files

Then S3: delete every key listed under prefix encrypted_files/
"""

# pyright: reportMissingImports=false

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

S3_PREFIX = "encrypted_files/"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Nuclear wipe of all encrypted file data (dry-run unless --execute)"
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform DB deletes and S3 deletions (backup DB first!)",
    )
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
        file_ids = [row[0] for row in db.query(EncryptedFile.id).all()]
        ar_ids = [row[0] for row in db.query(AccessRequest.id).all()]
        ref_ids = list(set(file_ids) | set(ar_ids))

        n_otp = (
            db.query(OTPVerification)
            .filter(OTPVerification.file_id.isnot(None))
            .count()
        )
        n_notif = (
            db.query(Notification).filter(Notification.reference_id.in_(ref_ids)).count()
            if ref_ids
            else 0
        )
        n_ef = len(file_ids)
        n_ar = len(ar_ids)

        try:
            s3_keys = s3_service.list_object_keys_under_prefix(S3_PREFIX)
            n_s3 = len(s3_keys)
        except Exception as e:
            print("WARN: could not list S3 keys:", e)
            s3_keys = []
            n_s3 = 0

        print("Nuclear wipe - dry-run summary")
        print(f"  encrypted_files rows: {n_ef}")
        print(f"  access_requests rows: {n_ar}")
        print(f"  otp_verifications (any file_id set): {n_otp}")
        print(f"  notifications (reference_id in file/access ids): {n_notif}")
        print(f"  S3 objects under {S3_PREFIX!r}: {n_s3}")
        print("  users / audit_logs / security_alerts: NOT touched")

        if not args.execute:
            print("\nDry-run only. Back up the database, then run with --execute if you mean it.")
            return 0

        # DB transaction
        deleted_notif = 0
        if ref_ids:
            deleted_notif = (
                db.query(Notification)
                .filter(Notification.reference_id.in_(ref_ids))
                .delete(synchronize_session=False)
            )
        deleted_otp = (
            db.query(OTPVerification)
            .filter(OTPVerification.file_id.isnot(None))
            .delete(synchronize_session=False)
        )
        deleted_ar = db.query(AccessRequest).delete(synchronize_session=False)
        deleted_ef = db.query(EncryptedFile).delete(synchronize_session=False)
        db.commit()

        print(
            f"\nDB committed: notifications={deleted_notif}, "
            f"otp_verifications={deleted_otp}, access_requests={deleted_ar}, "
            f"encrypted_files={deleted_ef}"
        )

        s3_ok = 0
        s3_err = 0
        refresh_keys = s3_service.list_object_keys_under_prefix(S3_PREFIX)
        for key in refresh_keys:
            try:
                s3_service.delete_file(key)
                s3_ok += 1
            except Exception as ex:
                s3_err += 1
                print(f"  S3 delete failed: {key!r} -> {ex}")

        print(f"S3 deleted: {s3_ok} object(s); failures: {s3_err}")
        if s3_err:
            print("If S3 failed partially, fix credentials/network and delete remaining keys in console or re-run.")
        return 0 if s3_err == 0 else 3
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
