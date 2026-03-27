"""
AWS S3 adapter for encrypted file blobs only.

The backend never decrypts; this module stores/retrieves raw encrypted bytes.
Do not log object bodies or credentials.
"""

from __future__ import annotations

import os
from typing import BinaryIO, List, Union

try:
    from dotenv import load_dotenv

    _BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    load_dotenv(os.path.join(_BACKEND_ROOT, ".env"))
except ImportError:
    pass

import boto3
from botocore.exceptions import ClientError


class StorageObjectNotFound(Exception):
    """Raised when the S3 object key does not exist."""


def _s3_client():
    # .env may set AWS_REGION= with no value; botocore then builds https://s3..amazonaws.com.
    for _env_key in ("AWS_REGION", "AWS_DEFAULT_REGION"):
        _v = os.environ.get(_env_key)
        if _v is not None and not str(_v).strip():
            os.environ.pop(_env_key, None)

    # boto3.client() on the default session also reads empty region from env — use Session + non-empty region.
    region = (os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "").strip()
    if not region:
        region = "us-east-1"
    access_key = (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip() or None
    secret_key = (os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip() or None
    sess_kw = {"region_name": region}
    if access_key and secret_key:
        sess_kw["aws_access_key_id"] = access_key
        sess_kw["aws_secret_access_key"] = secret_key
    return boto3.Session(**sess_kw).client("s3")


def _bucket_name() -> str:
    name = (os.environ.get("AWS_BUCKET_NAME") or "").strip()
    if not name:
        raise RuntimeError("AWS_BUCKET_NAME environment variable is not set")
    return name


def upload_file(file_obj: Union[bytes, BinaryIO], storage_path: str) -> None:
    """
    Upload encrypted blob to S3. storage_path is the S3 object key (matches DB storage_path).

    file_obj may be bytes or a readable binary file-like object.
    """
    body = file_obj if isinstance(file_obj, (bytes, bytearray)) else file_obj.read()
    _s3_client().put_object(
        Bucket=_bucket_name(),
        Key=storage_path,
        Body=body,
    )


def object_exists(storage_path: str) -> bool:
    """Return True if the object key exists in the configured bucket (HEAD)."""
    try:
        _s3_client().head_object(Bucket=_bucket_name(), Key=storage_path)
        return True
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def download_file(storage_path: str) -> bytes:
    """Download encrypted blob bytes from S3."""
    try:
        resp = _s3_client().get_object(Bucket=_bucket_name(), Key=storage_path)
        return resp["Body"].read()
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            raise StorageObjectNotFound(storage_path) from e
        raise


def delete_file(storage_path: str) -> None:
    """Remove object from S3 (idempotent: missing keys are OK)."""
    _s3_client().delete_object(Bucket=_bucket_name(), Key=storage_path)


def list_object_keys_under_prefix(prefix: str) -> List[str]:
    """List all object keys with the given prefix (for maintenance scripts)."""
    client = _s3_client()
    bucket = _bucket_name()
    keys: List[str] = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents") or []:
            keys.append(obj["Key"])
    return keys
