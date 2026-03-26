"""
Remove sample-user files: (1) DB records for users that no longer exist,
(2) orphaned encrypted blobs in S3 (no DB record).
Run from backend folder: python cleanup_orphan_files.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.database import SessionLocal
from app.models.encrypted_file import EncryptedFile
from app.models.user import User
from app.services import s3_service


def run():
    db = SessionLocal()
    try:
        valid_user_ids = {u.id for u in db.query(User.id).all()}
        # Remove file records whose owner was deleted (e.g. ahad, test users)
        orphan_files = (
            db.query(EncryptedFile).filter(~EncryptedFile.user_id.in_(valid_user_ids)).all()
            if valid_user_ids else []
        )
        for f in orphan_files:
            db.delete(f)
            print(f"Removed DB record for file: {f.original_filename} (owner no longer exists)")
        if orphan_files:
            db.commit()
        valid_keys = {f.storage_path for f in db.query(EncryptedFile).all()}
    finally:
        db.close()

    try:
        keys = s3_service.list_object_keys_under_prefix("encrypted_files/")
    except Exception as e:
        print(f"S3 cleanup skipped (configure AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION, AWS_BUCKET_NAME): {e}")
        return

    removed = 0
    for key in keys:
        if key not in valid_keys:
            try:
                s3_service.delete_file(key)
                print(f"Removed orphaned S3 object: {key}")
                removed += 1
            except Exception as e:
                print(f"Could not remove {key}: {e}")

    print(f"Done. Removed {removed} orphaned S3 object(s).")


if __name__ == "__main__":
    run()
