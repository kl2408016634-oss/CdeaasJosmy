# Phase B smoke test report (English)

**Date:** 26 March 2026  
**Scope:** User and admin flows — registration, login with OTP, encrypted upload, file list, decrypt step-up (OTP verify + encrypted download), file delete, admin dashboard.  
**Environment:** Local backend `http://127.0.0.1:8000`, SQLite + S3 as configured in `backend/.env` (same machine as test run).

## How this was tested

| Method | Description |
|--------|-------------|
| Health | `GET /` returned `status: running`. |
| Automated API smoke | `backend/scripts/phase_b_smoke_test.py` — disposable `@smoke.test` accounts; login OTP read from DB (`simulated_emails`, matching production behaviour where inbox is only available after session token exists); decrypt OTP read from `GET /email/inbox` after `POST /otp/request`. |
| Frontend bundle | `npm run build` in `frontend` — **compiled successfully**. |

The script exercises **server-side** behaviour for the decrypt path (OTP verification + download of the ciphertext). It does **not** run a browser or Web Crypto AES decryption; for the viva, complete that once in the UI to show plaintext recovery end-to-end.

## Results summary

| Step | Result | Notes |
|------|--------|-------|
| 1. Register test user | **PASS** | `POST /auth/register` |
| 2. Register second account → promote to admin (DB, smoke only) | **PASS** | Admin role required for `/admin/*`; promotion applied only to disposable `pb_admin_*@smoke.test` user. |
| 3. Login as user (password → login OTP → `POST /auth/verify-login`) | **PASS** | **Bearer session token** issued in `DEV_MODE` (legacy string prefix `mock-firebase-token-…` is naming only; **encrypted blobs use AWS S3**, not Firebase Storage). |
| 4. `GET /auth/me` | **PASS** | Bearer auth OK. |
| 5. Upload encrypted blob | **PASS** | `POST /files/upload` with SHA-256 integrity fields; S3 key pattern `encrypted_files/{user_id}/{file_id}`. |
| 6. List files | **PASS** | `GET /files/list` includes new `file_id`. |
| 7. Decrypt flow — request OTP | **PASS** | `POST /otp/request` with `action_type: decrypt`. |
| 8. Decrypt flow — verify OTP | **PASS** | `POST /otp/verify`; response `verified: true`. |
| 9. Download after OTP | **PASS** | `GET /files/{file_id}/download` returned HTTP 200 and non-empty ciphertext. |
| 10. Delete file (optional) | **PASS** | `DELETE /files/{file_id}` returned success. |
| 11. Login as admin (with OTP) | **PASS** | Same login + verify flow. |
| 12. Admin dashboard | **PASS** | `GET /admin/dashboard` HTTP 200. |
| 13. Frontend production build | **PASS** | `npm run build` completed without errors. |

## Not run in this session

| Item | Reason |
|------|--------|
| Full UI click-through (React) | API-level smoke was requested and executed; recommend one manual pass: login → inbox for OTP → uploadEncrypt → my files → decrypt with OTP in browser. |
| Client-side AES decryption in browser | Not part of the automated script; backend OTP gate and blob download confirmed. |
| S3 Console verification | Plan optional: confirm object under `encrypted_files/...` in AWS console for demos. |

## Re-run

With the backend listening on port 8000:

```powershell
cd "CDEaaS\CDEaaS\backend"
python scripts/phase_b_smoke_test.py
```

Optional: `CDEaaS_SMOKE_API=https://your-api.example` for a remote base URL.

---

**Overall Phase B (automated + build): PASS** on the test date above.
