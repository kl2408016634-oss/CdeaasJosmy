"""
Smoke-test S3 config using the same env and client as the API.

Run from the backend folder (with venv active):
  python scripts/verify_s3_connection.py

Exit 0 if the bucket is reachable; nonzero otherwise.
Does not print secrets.
"""

from __future__ import annotations

import json
import os
import sys

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

os.chdir(_BACKEND_ROOT)

# debug-69663b.log is expected at the *workspace root*:
#   c:\Users\User\.cursor\CDEaaS Try\debug-69663b.log
# This script lives at:
#   ...\CDEaaS\CDEaaS\backend\scripts\verify_s3_connection.py
# So we need 3 ".." hops from backend/ to reach the workspace root.
_LOG_PATH = os.path.abspath(os.path.join(_BACKEND_ROOT, "..", "..", "..", "debug-69663b.log"))


def _debug_log(hypothesis_id: str, location: str, message: str, data: dict | None = None, run_id: str = "debug") -> None:
    """
    Minimal NDJSON logger to debug-69663b.log (debug workflow requirement).
    Never logs secrets.
    """
    try:
        payload = {
            "sessionId": "69663b",
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "timestamp": int(__import__("time").time() * 1000),
            "location": location,
            "message": message,
            "data": data or {},
        }
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, default=str) + "\n")
    except Exception:
        pass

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
        # #region agent log
        _debug_log("H0", "verify_s3_connection:bucket", "bucket missing", {"msg": str(e)[:200]})
        # #endregion
        print("FAIL:", e)
        print("Tip: copy .env.example to .env and set AWS_BUCKET_NAME.")
        return 1

    access_key_id = (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip()
    secret_key_present = bool((os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip())
    region = (os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "").strip()
    # #region agent log
    _debug_log(
        "H1",
        "verify_s3_connection:config",
        "loaded env for s3 verification",
        {
            "bucket": bucket,
            "region": region,
            "accessKeyIdPrefix": access_key_id[:6] if access_key_id else "",
            "hasSecretKey": secret_key_present,
        },
    )
    # #endregion

    if not (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip():
        # #region agent log
        _debug_log("H0", "verify_s3_connection:config", "missing AWS_ACCESS_KEY_ID", {})
        # #endregion
        print("FAIL: AWS_ACCESS_KEY_ID is not set in .env")
        return 1
    if not (os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip():
        # #region agent log
        _debug_log("H0", "verify_s3_connection:config", "missing AWS_SECRET_ACCESS_KEY", {})
        # #endregion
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
    # #region agent log
    _debug_log("H1", "verify_s3_connection:session", "session created", {"region": region or "us-east-1"})
    # #endregion

    # STS caller identity is helpful but can hang on restricted networks.
    # We skip it here to ensure the smoke test completes quickly.

    try:
        # Use an S3 client with fast timeouts for the smoke test.
        s3 = session.client("s3", config=fast_cfg)
        s3.head_bucket(Bucket=bucket)
    except ClientError as e:
        err = e.response.get("Error", {}) if getattr(e, "response", None) else {}
        code = err.get("Code", "")
        msg = err.get("Message", "") or str(e)
        # #region agent log
        _debug_log(
            "H2",
            "verify_s3_connection:head_bucket",
            "head_bucket denied",
            {"code": code, "message": msg[:300]},
        )
        # #endregion
        print("FAIL: head_bucket:", code or e)
        print("Check IAM policy actions, bucket policy/SCP, region matches bucket, and bucket name.")
        return 1
    except Exception as e:
        # #region agent log
        _debug_log(
            "H4",
            "verify_s3_connection:head_bucket",
            "unexpected exception",
            {"errType": type(e).__name__, "msg": str(e)[:300]},
        )
        # #endregion
        print("FAIL:", type(e).__name__, e)
        return 1

    print("OK: bucket", repr(bucket), "is reachable with current credentials.")
    # #region agent log
    _debug_log("H3", "verify_s3_connection:head_bucket", "head_bucket ok", {"bucket": bucket}, run_id="debug")
    # #endregion
    return 0


if __name__ == "__main__":
    sys.exit(main())
