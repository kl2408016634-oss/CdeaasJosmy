"""
Database Configuration (SQLAlchemy + SQLite)

Security Design Notes:
- Database stores ONLY encrypted file metadata, never plaintext content
- OTP records store hashed OTPs, never plaintext codes
- Audit logs are append-only by application logic
- SQLite is used for development; MySQL/PostgreSQL for production

Dev Performance Notes (for viva):
- SQLite WAL mode is enabled below to allow concurrent reads during writes,
  which significantly reduces "database is locked" errors on Windows.
- PRAGMA synchronous=NORMAL is still crash-safe (only the last transaction
  could be lost on sudden power failure — acceptable for local dev).
- busy_timeout prevents immediate failures when the DB is briefly locked.
- In production, MySQL/PostgreSQL handle concurrency natively.
- Cloud Postgres (e.g. Neon): use DATABASE_URL with ?sslmode=require for TLS.
"""

import os
import re
from urllib.parse import urlparse

from sqlalchemy import create_engine, event
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _normalize_database_url(url: str) -> str:
    """
    Normalize DATABASE_URL from the environment for SQLAlchemy:
    - Neon console often returns postgresql://... — this project uses the psycopg2 driver.
    - Neon requires TLS; if host looks like Neon and sslmode is missing, append sslmode=require.
    - Common .env typo: space before sslmode= makes the whole "neondb sslmode=..." the DB name; fix to ?sslmode=.
    """
    u = url.strip()
    u = re.sub(r"(/[^/?#]+) (sslmode=)", r"\1?\2", u, count=1, flags=re.IGNORECASE)
    low = u.lower()
    if low.startswith("postgresql://") and not low.startswith("postgresql+"):
        rest = u.split("://", 1)[1]
        u = f"postgresql+psycopg2://{rest}"
        low = u.lower()
    if "postgresql" in low and ".neon.tech" in low and "sslmode" not in low:
        u = f"{u}{('&' if '?' in u else '?')}sslmode=require"
    return u


# SQLite when DATABASE_URL is unset or empty; otherwise env wins (trimmed).
_env_db = os.getenv("DATABASE_URL")
if _env_db is None or not str(_env_db).strip():
    DATABASE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'cdeaas.db')}"
else:
    DATABASE_URL = _normalize_database_url(str(_env_db))

# Log a safe hint in cloud logs (never print credentials).
if "postgresql" in DATABASE_URL.lower():
    try:
        p = urlparse(DATABASE_URL)
        print(f"[DB] Using PostgreSQL host={p.hostname} db={(p.path or '/').strip('/') or '(default)'}")
    except Exception:
        print("[DB] Using PostgreSQL (URL parsed for logging only failed — check DATABASE_URL shape).")

_engine_kwargs = {
    "echo": False,
    "pool_pre_ping": True,
}
# check_same_thread is SQLite-only; PostgreSQL/MySQL drivers reject unknown kwargs.
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **_engine_kwargs)


# ── SQLite dev-mode performance tuning ────────────────────────────
# These PRAGMAs make SQLite significantly faster on Windows during
# development.  They do NOT weaken security or data integrity.
# In production (MySQL/PostgreSQL), this listener is a no-op.
@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_conn, connection_record):
    if DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")       # concurrent reads
        cursor.execute("PRAGMA synchronous=NORMAL")      # still crash-safe
        cursor.execute("PRAGMA busy_timeout=5000")        # wait 5s vs instant fail
        cursor.execute("PRAGMA cache_size=-8000")         # 8 MB page cache
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """
    Dependency injection for database sessions.
    Ensures sessions are properly closed after each request.
    This is a FastAPI dependency pattern.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
