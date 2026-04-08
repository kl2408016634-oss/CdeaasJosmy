"""
CDEaaS - Cloud Data Encryption as a Service
Main FastAPI Application Entry Point

Security Design Notes (for viva):
- This backend NEVER handles plaintext files
- Encryption is performed client-side (AES-256-GCM)
- Backend only stores encrypted blobs and metadata
- All sensitive actions are audit-logged
- Firebase Authentication provides identity verification
- OTP adds a second verification layer for decryption

Dev-Mode Performance Notes (for viva — why the app may feel slow locally):
────────────────────────────────────────────────────────────────────────
1. bcrypt password hashing is intentionally slow (~100 ms per hash) — this
   is a SECURITY FEATURE, not a bug.  It makes brute-force attacks infeasible.
2. SMTP email delivery (OTP) opens a fresh TLS connection to Gmail on each
   request (~1-3 s).  A production system would use an async mail queue.
3. SQLite is single-writer; each db.commit() calls fsync which is slow on
   Windows/NTFS (~5-50 ms).  WAL mode (enabled in database.py) mitigates this.
4. Pattern-based security alert analysis scans the full audit_logs table.
   It is throttled to once per 30 s during development (admin.py).
5. Firebase token verification (production mode) adds network round-trip.
   DEV_MODE uses local mock tokens and skips this latency entirely.
None of these affect security correctness — they are inherent costs of the
security architecture that would be masked by production infrastructure
(connection pooling, async workers, cloud SQL).
"""

from typing import Dict, List, Optional
import logging
import os

# Folder with app/, venv/, .env (README: cd CDEaaS\CDEaaS — NOT the parent CDEaaS only).
_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
try:
    from dotenv import load_dotenv

    _env_primary = os.path.join(_BACKEND_ROOT, ".env")
    load_dotenv(_env_primary)
    # Optional: older layout had .env one level up — fill only keys not set by primary file.
    _env_alt = os.path.abspath(os.path.join(_BACKEND_ROOT, "..", ".env"))
    if os.path.isfile(_env_alt) and os.path.abspath(_env_alt) != os.path.abspath(_env_primary):
        load_dotenv(_env_alt, override=False)
except ImportError:
    _env_primary = os.path.join(_BACKEND_ROOT, ".env")

from fastapi import FastAPI, HTTPException
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.database import engine, Base
from app.routes import files, auth, otp, admin, email, activity, access, notifications
from app.services.email_service import is_smtp_configured

app = FastAPI(
    title="CDEaaS API",
    description="Cloud Data Encryption as a Service - Backend API",
    version="1.0.0",
)


def _load_cors_allowlist() -> Optional[List[str]]:
    """If unset or empty, allow all origins (local dev). If set, comma-separated exact origins."""
    if os.getenv("CDEAAS_CORS_ALLOW_ALL", "").lower() in ("1", "true", "yes"):
        return None
    raw = (os.getenv("CDEAAS_CORS_ORIGINS") or "").strip()
    if not raw:
        return None
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    # When allowlist is set, browsers on the React dev server still use http://localhost:3000 — add if missing.
    for dev_o in ("http://localhost:3000", "http://127.0.0.1:3000"):
        if dev_o not in origins:
            origins.append(dev_o)
    return origins


CORS_ALLOWLIST = _load_cors_allowlist()
CORS_MIDDLEWARE_ORIGINS = CORS_ALLOWLIST if CORS_ALLOWLIST else ["*"]


@app.on_event("startup")
async def _startup_storage_warning():
    # DEV: confirms which s3_service.py the server loaded (wrong path = old code / duplicate project folder).
    if os.getenv("DEV_MODE", "true").lower() == "true":
        from app.services import s3_service as _s3_mod

        print(f"[CDEaaS] S3 adapter file: {os.path.abspath(_s3_mod.__file__)}")
    if not (os.environ.get("AWS_BUCKET_NAME") or "").strip():
        print(
            "[CDEaaS] AWS_BUCKET_NAME is not set in backend/.env — "
            "S3-backed routes (upload, download, delete) will return HTTP 503 until it and valid credentials are set."
        )
    if is_smtp_configured():
        if (os.environ.get("RESEND_API_KEY") or "").strip():
            print("[CDEaaS] Email: Resend configured (RESEND_API_KEY).")
        else:
            print("[CDEaaS] Email: SMTP configured (SMTP_EMAIL + SMTP_PASSWORD).")
    else:
        print(
            "[CDEaaS] Email: not configured — set RESEND_API_KEY or "
            "SMTP_EMAIL + SMTP_PASSWORD. See docs/EMAIL_PRODUCTION.md"
        )
    if os.getenv("CDEAAS_CORS_ALLOW_ALL", "").lower() in ("1", "true", "yes"):
        print("[CDEaaS] CORS: CDEAAS_CORS_ALLOW_ALL is set — allow_origins=* (debug only; unset for production).")


# CORS: local dev allows *; production set CDEAAS_CORS_ORIGINS=https://your-app.com,https://www.your-app.com
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_MIDDLEWARE_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)


def _cors_headers(request: Request, extra: Optional[Dict[str, str]] = None):
    """Match middleware: wildcard in dev; in production echo allowed Origin when present."""
    h = {
        "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, PATCH",
        "Access-Control-Allow-Headers": "*",
    }
    origin = request.headers.get("origin")
    if CORS_ALLOWLIST is None:
        h["Access-Control-Allow-Origin"] = "*"
    elif origin and origin in CORS_ALLOWLIST:
        h["Access-Control-Allow-Origin"] = origin
    elif not origin and CORS_ALLOWLIST:
        h["Access-Control-Allow-Origin"] = CORS_ALLOWLIST[0]
    # Cross-origin request from a non-allowed Origin: omit header (browser may hide body — avoid fake ACAO)

    if extra:
        h.update(extra)
    return h


@app.exception_handler(RequestValidationError)
async def _cors_validation_handler(request: Request, exc: RequestValidationError):
    response = await request_validation_exception_handler(request, exc)
    for k, v in _cors_headers(request).items():
        response.headers[k] = v
    return response


@app.exception_handler(HTTPException)
async def _cors_http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=_cors_headers(request, exc.headers),
    )


@app.exception_handler(RuntimeError)
async def _cors_runtime_handler(request: Request, exc: RuntimeError):
    """S3 helpers raise RuntimeError for missing AWS_BUCKET_NAME — return JSON + CORS (not plain 500)."""
    msg = str(exc)
    if "AWS_BUCKET_NAME" in msg:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Server storage is not configured. Set AWS_BUCKET_NAME (and AWS credentials) in the backend .env file.",
            },
            headers=_cors_headers(request),
        )
    import traceback

    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers=_cors_headers(request),
    )


@app.exception_handler(Exception)
async def _cors_unhandled_handler(request: Request, exc: Exception):
    # Lets the browser show JSON errors instead of a misleading CORS failure on plain 500s.
    import traceback

    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers=_cors_headers(request),
    )


# Register route modules
app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(files.router, prefix="/files", tags=["Encrypted Files"])
app.include_router(otp.router, prefix="/otp", tags=["OTP Verification"])
app.include_router(admin.router, prefix="/admin", tags=["Admin"])
app.include_router(email.router, prefix="/email", tags=["Email Inbox"])
app.include_router(activity.router, prefix="/activity", tags=["User Activity"])
app.include_router(access.router, prefix="/access", tags=["Access Requests"])
app.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])


# Import all models so SQLAlchemy knows about them, then create tables
from app.models import User, EncryptedFile, OTPVerification, AuditLog, SimulatedEmail, AccessRequest, Notification, SecurityAlertModel, SystemSetting

_DB_SCHEMA_READY = False
try:
    Base.metadata.create_all(bind=engine)
    _DB_SCHEMA_READY = True
    print("[DB] create_all completed; tables are available.")
except Exception as e:
    print(
        "[DB] ERROR: create_all failed — server will start for /health but DB-backed routes will error. "
        "Check DATABASE_URL (Neon: postgresql+psycopg2://… and sslmode=require), credentials, and network. "
        f"Detail: {e}"
    )


# ── Auto-migrate: add new columns to existing tables if missing ──
from sqlalchemy import inspect, text

_log_migrate = logging.getLogger(__name__)


def _verify_core_schema() -> None:
    """
    Fail fast if legacy migrations left required columns missing.
    Catches silent partial failures before routes hit ProgrammingError (500).
    """
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    missing: List[str] = []
    if "users" in tables:
        cols = {c["name"] for c in inspector.get_columns("users")}
        for name in ("is_suspended", "deleted_at"):
            if name not in cols:
                missing.append(f"users.{name}")
    if "encrypted_files" in tables:
        cols = {c["name"] for c in inspector.get_columns("encrypted_files")}
        if "scheduled_delete_at" not in cols:
            missing.append("encrypted_files.scheduled_delete_at")
    if missing:
        msg = (
            "[Migration] Schema verification FAILED — missing: "
            + ", ".join(missing)
            + ". Run failed mid-migration or DATABASE_URL points at an old schema."
        )
        _log_migrate.error(msg)
        raise RuntimeError(msg)


def migrate_db():
    """Add any new columns/tables that don't exist yet in old databases."""
    # SQLite accepts DATETIME; PostgreSQL does not — use TIMESTAMP for portable DDL.
    dt_type = "TIMESTAMP"
    inspector = inspect(engine)
    if "encrypted_files" in inspector.get_table_names():
        existing = [col["name"] for col in inspector.get_columns("encrypted_files")]
        with engine.connect() as conn:
            if "security_level" not in existing:
                conn.execute(text("ALTER TABLE encrypted_files ADD COLUMN security_level VARCHAR(20) DEFAULT 'enhanced' NOT NULL"))
                conn.commit()
            if "pbkdf2_iterations" not in existing:
                conn.execute(text("ALTER TABLE encrypted_files ADD COLUMN pbkdf2_iterations INTEGER DEFAULT 100000 NOT NULL"))
                conn.commit()
            if "salt" not in existing:
                conn.execute(text("ALTER TABLE encrypted_files ADD COLUMN salt VARCHAR(64)"))
                conn.commit()
                print("[Migration] Added salt column to encrypted_files table")
        # ── Admin scheduled deletion columns ──
        with engine.connect() as conn:
            if "scheduled_delete_at" not in existing:
                conn.execute(text(f"ALTER TABLE encrypted_files ADD COLUMN scheduled_delete_at {dt_type}"))
                conn.commit()
                print("[Migration] Added scheduled_delete_at column to encrypted_files table")
            if "delete_reason" not in existing:
                conn.execute(text("ALTER TABLE encrypted_files ADD COLUMN delete_reason TEXT"))
                conn.commit()
                print("[Migration] Added delete_reason column to encrypted_files table")
            if "scheduled_by" not in existing:
                conn.execute(text("ALTER TABLE encrypted_files ADD COLUMN scheduled_by VARCHAR(255)"))
                conn.commit()
                print("[Migration] Added scheduled_by column to encrypted_files table")

    if "users" in inspector.get_table_names():
        existing = [col["name"] for col in inspector.get_columns("users")]
        with engine.connect() as conn:
            if "password_hash" not in existing:
                conn.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
                conn.commit()
                print("[Migration] Added password_hash column to users table")
            if "is_suspended" not in existing:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN is_suspended BOOLEAN DEFAULT false NOT NULL")
                )
                conn.commit()
                print("[Migration] Added is_suspended column to users table")
            if "deleted_at" not in existing:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN deleted_at {dt_type}"))
                conn.commit()
                print("[Migration] Added deleted_at column to users table")
    if "access_requests" in inspector.get_table_names():
        existing = [col["name"] for col in inspector.get_columns("access_requests")]
        with engine.connect() as conn:
            if "approved_by_id" not in existing:
                conn.execute(text("ALTER TABLE access_requests ADD COLUMN approved_by_id VARCHAR(36)"))
                conn.commit()
                print("[Migration] Added approved_by_id to access_requests")
            if "approved_by_email" not in existing:
                conn.execute(text("ALTER TABLE access_requests ADD COLUMN approved_by_email VARCHAR(255)"))
                conn.commit()
                print("[Migration] Added approved_by_email to access_requests")
            if "approved_by_role" not in existing:
                conn.execute(text("ALTER TABLE access_requests ADD COLUMN approved_by_role VARCHAR(20)"))
                conn.commit()
                print("[Migration] Added approved_by_role to access_requests")
    # Create security_alerts table if it doesn't exist (new in this version)
    if "security_alerts" not in inspector.get_table_names():
        SecurityAlertModel.__table__.create(bind=engine)
        print("[Migration] Created security_alerts table")

    # Backfill NULL created_at in otp_verifications (server_default was not applied)
    if "otp_verifications" in inspector.get_table_names():
        with engine.connect() as conn:
            updated = conn.execute(
                text("UPDATE otp_verifications SET created_at = expires_at WHERE created_at IS NULL AND expires_at IS NOT NULL")
            )
            conn.commit()
            if updated.rowcount:
                print(f"[Migration] Backfilled created_at for {updated.rowcount} OTP records")
        # Add resource_id for admin actions (suspend_user, role_change, revoke keyed by file or user)
        ocols = [c["name"] for c in inspector.get_columns("otp_verifications")]
        if "resource_id" not in ocols:
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE otp_verifications ADD COLUMN resource_id VARCHAR(36)"))
                conn.commit()
                print("[Migration] Added resource_id to otp_verifications")

    _verify_core_schema()
    _log_migrate.info("[Migration] Core schema verified (users + encrypted_files columns present).")


try:
    migrate_db()
except Exception:
    _log_migrate.exception(
        "[Migration] FAILED — migration or schema verification did not complete. "
        "See traceback; fix SQL/permissions. PostgreSQL requires TIMESTAMP (not DATETIME) for date columns."
    )
    raise


## ── Seed admin account ──────────────────────────────────────────
from app.database import SessionLocal
from app.models.user import User
import bcrypt as _bcrypt
import uuid as _uuid


def seed_accounts():
    """
    Seed the admin account with a real hashed password.
    Regular users are created through the /auth/register endpoint.
    """
    admin_email = "cdeaasmin@gmail.com"
    admin_password = "Admin@2026"

    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == admin_email).first()
        if not existing:
            user = User(
                id=str(_uuid.uuid4()),
                firebase_uid="mock-uid-cdeaasmingmailcom",
                email=admin_email,
                display_name="CDEaaS Admin",
                password_hash=_bcrypt.hashpw(admin_password.encode("utf-8"), _bcrypt.gensalt()).decode("utf-8"),
                role="admin",
            )
            db.add(user)
            db.commit()
            print(f"[Seed] Admin created: {admin_email} (password: {admin_password})")
        else:
            # Ensure admin has a password hash
            if not existing.password_hash:
                existing.password_hash = _bcrypt.hashpw(admin_password.encode("utf-8"), _bcrypt.gensalt()).decode("utf-8")
                db.commit()
                print(f"[Seed] Admin password hash set for: {admin_email}")
            if existing.role != "admin":
                existing.role = "admin"
                db.commit()
                print(f"[Seed] Updated role for {admin_email} -> admin")
            else:
                print(f"[Seed] Admin exists: {admin_email}")
    except Exception as e:
        print(f"[Seed] Warning: {e}")
        db.rollback()
    finally:
        db.close()


try:
    seed_accounts()
except Exception as e:
    print(f"[Seed] Warning: {e}")


@app.get("/")
def root():
    """Health check endpoint."""
    return {
        "service": "CDEaaS",
        "status": "running",
        "security_note": "This API never handles plaintext files",
    }


def _s3_env_flags() -> Dict[str, bool]:
    """Non-secret sanity check for Render: are AWS vars present (not whether S3 call succeeds)."""
    bucket = (os.environ.get("AWS_BUCKET_NAME") or "").strip()
    key_id = (os.environ.get("AWS_ACCESS_KEY_ID") or "").strip()
    secret = (os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip()
    region = (os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "").strip()
    return {
        "s3_env_ready": bool(bucket and key_id and secret),
        "aws_region_set": bool(region),
        "has_bucket": bool(bucket),
        "has_key_id": bool(key_id),
        "has_secret": bool(secret),
        "bucket_prefix": bucket[:6] + "…" if len(bucket) > 6 else bucket or "(empty)",
        "key_id_prefix": key_id[:6] + "…" if len(key_id) > 6 else key_id or "(empty)",
    }


@app.get("/health")
def health():
    """Dedicated health endpoint for platform probes."""
    flags = _s3_env_flags()
    return {
        "service": "CDEaaS",
        "status": "ok",
        # True when Resend API key or SMTP credentials are set (no secrets returned).
        "smtp_configured": is_smtp_configured(),
        "database_schema_ready": _DB_SCHEMA_READY,
        **flags,
    }
