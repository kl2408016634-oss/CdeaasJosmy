"""
JWT auth smoke test: POST /auth/register then GET /auth/me (normal + spaced Bearer).

Run from backend root (folder that contains app/):
  python scripts/verify_auth_jwt_e2e.py

- If DATABASE_URL is unset or empty in the environment before Python starts, uses a
  temporary SQLite file _auth_verify_tmp.db next to app/ (so .env Neon URL does not override:
  set DATABASE_URL explicitly if you need Neon for this script).
- Forces DEV_MODE=true unless already set.
Exit 0 = PASS, 1 = FAIL.
"""
from __future__ import annotations

import os
import sys
import time

_backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_db = (os.environ.get("DATABASE_URL") or "").strip()
if not _db:
    os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_backend_root, '_auth_verify_tmp.db')}"

if not (os.environ.get("DEV_MODE") or "").strip():
    os.environ["DEV_MODE"] = "true"

if _backend_root not in sys.path:
    sys.path.insert(0, _backend_root)

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402


def main() -> int:
    em = f"v_{int(time.time())}@verify.local"
    c = TestClient(app)
    r = c.post(
        "/auth/register",
        json={"email": em, "password": "VerifyPass9", "display_name": "V"},
    )
    if r.status_code != 200:
        print("FAIL register", r.status_code, r.text[:500])
        return 1
    tok = r.json().get("token") or ""
    if len(tok.split(".")) != 3:
        print("FAIL token shape, segments=", len(tok.split(".")))
        return 1
    r2 = c.get("/auth/me", headers={"Authorization": f"Bearer {tok}"})
    if r2.status_code != 200 or r2.json().get("email") != em:
        print("FAIL /auth/me", r2.status_code, r2.text[:400])
        return 1
    r3 = c.get("/auth/me", headers={"Authorization": f"Bearer  {tok}  "})
    if r3.status_code != 200:
        print("FAIL /auth/me spaced Bearer", r3.status_code, r3.text[:400])
        return 1
    print("PASS verify_auth_jwt_e2e", em)
    return 0


if __name__ == "__main__":
    sys.exit(main())
