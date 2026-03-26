"""
Map S3 / boto failures to HTTPException so browsers always get JSON + CORS headers.

Plain uncaught exceptions from sync routes can surface as Starlette's text/plain 500
without Access-Control-Allow-Origin, which Chrome reports as a CORS error.
"""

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
        raise HTTPException(status_code=503, detail=_DETAIL) from e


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
        raise HTTPException(status_code=503, detail=_DETAIL) from e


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
        raise HTTPException(status_code=503, detail=_DETAIL) from e
