"""
Map S3 / boto failures to HTTPException so browsers always get JSON + CORS headers.

Plain uncaught exceptions from sync routes can surface as Starlette's text/plain 500
without Access-Control-Allow-Origin, which Chrome reports as a CORS error.
"""

from __future__ import annotations

from fastapi import HTTPException
from botocore.exceptions import BotoCoreError, ClientError

from app.services import s3_service

_DETAIL = (
    "Server storage is not configured or unavailable. "
    "Set AWS_BUCKET_NAME, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_REGION in backend .env."
)

# Botocore raises ValueError when the resolved endpoint is malformed (e.g. https://s3..amazonaws.com
# when the effective region is empty and the default session is used elsewhere).
_DETAIL_BAD_REGION = (
    "S3 endpoint is invalid, usually because AWS_REGION (or AWS_DEFAULT_REGION) is missing or empty in backend/.env. "
    "Set it to your bucket's region (for example us-east-1 or ap-southeast-1) and restart the backend."
)


def _detail_from_s3_exception(exc: BaseException) -> str:
    """Return a safe, actionable message for common AWS S3 errors (no secrets)."""
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {}) if getattr(exc, "response", None) else {}
        code = str(err.get("Code", "") or "")
        if code in ("AccessDenied", "403"):
            return (
                "S3 AccessDenied: IAM user lacks permission for this bucket/object. "
                "In AWS IAM, attach a policy with s3:GetObject, s3:PutObject, s3:DeleteObject (and ListBucket if needed) "
                "scoped to your AWS_BUCKET_NAME. Redeploy after fixing."
            )
        if code in ("NoSuchBucket", "NotFound") and "Bucket" in str(err.get("Message", "")):
            return (
                "S3 NoSuchBucket: AWS_BUCKET_NAME does not exist in this account or is spelled wrong. "
                "Check the exact bucket name in S3 console and match Render env."
            )
        if code in ("InvalidAccessKeyId", "SignatureDoesNotMatch"):
            return (
                "S3 rejected credentials: InvalidAccessKeyId or bad secret (SignatureDoesNotMatch). "
                "Regenerate IAM access keys in AWS, paste fresh AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY on Render (no spaces). Redeploy."
            )
        if code in ("PermanentRedirect", "301"):
            return (
                "S3 region mismatch: bucket is in another region. Set AWS_REGION on Render to the bucket's region "
                "(S3 console → bucket → Properties → AWS Region)."
            )
        if code == "IllegalLocationConstraintException":
            return (
                "S3 IllegalLocationConstraint: AWS_REGION must match the bucket's region. "
                "Update AWS_REGION on Render to match the bucket, then redeploy."
            )
        if code:
            return f"S3 error ({code}). Verify bucket name, region, and IAM permissions on AWS. See Render logs for details."
    if isinstance(exc, BotoCoreError):
        return (
            "S3 connection error (network/timeout/botocore). Check AWS_REGION matches the bucket region, "
            "credentials on Render are correct, and outbound HTTPS to AWS is allowed. "
            "Open GET /health — if s3_env_ready is false, add AWS_BUCKET_NAME and IAM keys on Render."
        )
    return _DETAIL


def upload_encrypted_blob(content: bytes, storage_path: str) -> None:
    try:
        s3_service.upload_file(content, storage_path)
    except RuntimeError as e:
        if "AWS_BUCKET_NAME" in str(e):
            raise HTTPException(
                status_code=503,
                detail="Server storage is not configured. Set AWS_BUCKET_NAME (and AWS credentials) in the backend .env file.",
            ) from e
        raise HTTPException(status_code=503, detail=_DETAIL) from e
    except (ValueError, BotoCoreError, ClientError) as e:
        if isinstance(e, ValueError) and "Invalid endpoint" in str(e):
            raise HTTPException(status_code=503, detail=_DETAIL_BAD_REGION) from e
        raise HTTPException(status_code=503, detail=_detail_from_s3_exception(e)) from e


def download_encrypted_blob(storage_path: str) -> bytes:
    try:
        return s3_service.download_file(storage_path)
    except s3_service.StorageObjectNotFound:
        raise
    except RuntimeError as e:
        if "AWS_BUCKET_NAME" in str(e):
            raise HTTPException(
                status_code=503,
                detail="Server storage is not configured. Set AWS_BUCKET_NAME (and AWS credentials) in the backend .env file.",
            ) from e
        raise HTTPException(status_code=503, detail=_DETAIL) from e
    except (ValueError, BotoCoreError, ClientError) as e:
        if isinstance(e, ValueError) and "Invalid endpoint" in str(e):
            raise HTTPException(status_code=503, detail=_DETAIL_BAD_REGION) from e
        raise HTTPException(status_code=503, detail=_detail_from_s3_exception(e)) from e


def delete_encrypted_blob(storage_path: str) -> None:
    try:
        s3_service.delete_file(storage_path)
    except RuntimeError as e:
        if "AWS_BUCKET_NAME" in str(e):
            raise HTTPException(
                status_code=503,
                detail="Server storage is not configured. Set AWS_BUCKET_NAME (and AWS credentials) in the backend .env file.",
            ) from e
        raise HTTPException(status_code=503, detail=_DETAIL) from e
    except (ValueError, BotoCoreError, ClientError) as e:
        if isinstance(e, ValueError) and "Invalid endpoint" in str(e):
            raise HTTPException(status_code=503, detail=_DETAIL_BAD_REGION) from e
        raise HTTPException(status_code=503, detail=_detail_from_s3_exception(e)) from e
