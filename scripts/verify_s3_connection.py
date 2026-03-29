"""
Smoke-test S3 config using the same env and client as the API.

Run from the backend folder (with venv active):
  python scripts/verify_s3_connection.py

Exit 0 if the bucket is reachable; nonzero otherwise.
Does not print secrets.
"""

from __future__ import annotations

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
    print("Install dependencies: pip install python-dotenv")
    sys.exit(1)


def main() -> int:
    from botocore.exceptions import ClientError
    import boto3
    from botocore.config import Config

    from app.services import s3_service

    try:
        bucket = s3_service._bucket_name()
    except RuntimeError as e:
        print("FAIL:", e)
        print("Tip: copy .env.example to .env and set AWS_BUCKET_NAME.")
        return 1

    access_key_id = (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip()
    region = (os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "").strip()

    if not (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip():
        print("FAIL: AWS_ACCESS_KEY_ID is not set in .env")
        return 1
    if not (os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip():
        print("FAIL: AWS_SECRET_ACCESS_KEY is not set in .env")
        return 1

    # Make calls fail fast in local dev environments (avoid hanging).
    fast_cfg = Config(connect_timeout=3, read_timeout=3, retries={"max_attempts": 1})

    # Avoid boto3's default credential chain (can hang on some Windows setups).
    # Use explicit env credentials only (safe: we don't log them).
    session = boto3.Session(
        aws_access_key_id=access_key_id,
        aws_secret_access_key=(os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip(),
        region_name=region or "us-east-1",
    )

    # STS caller identity is helpful but can hang on restricted networks.
    # We skip it here to ensure the smoke test completes quickly.

    try:
        # Use an S3 client with fast timeouts for the smoke test.
        s3 = session.client("s3", config=fast_cfg)
        s3.head_bucket(Bucket=bucket)
    except ClientError as e:
        err = e.response.get("Error", {}) if getattr(e, "response", None) else {}
        code = err.get("Code", "")
        print("FAIL: head_bucket:", code or e)
        print("Check IAM policy actions, bucket policy/SCP, region matches bucket, and bucket name.")
        return 1
    except Exception as e:
        print("FAIL:", type(e).__name__, e)
        return 1

    print("OK: bucket", repr(bucket), "is reachable with current credentials.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
