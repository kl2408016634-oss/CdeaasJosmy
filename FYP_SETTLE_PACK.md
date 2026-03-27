# CDEaaS / JOSMY — settle pack (demo, hygiene, deploy, viva)

Single reference page for wrapping up the project on demo / viva day. **Do not commit `.env` or real AWS keys.**

**Canonical API code:** Edit **[`app/`](app/)** at **repo root** (same code GitHub and App Runner use). The old nested `backend/` tree is **gitignored**; do not rely on it for commits.

**Doc vs code:** Encrypted files are stored in **Amazon S3**. For thesis/report wording (Abstract, Introduction, Architecture) in English, see [`FYP_REPORT_CORE_SECTIONS_EN.md`](FYP_REPORT_CORE_SECTIONS_EN.md) and the audit log [`REPORT_AWS_CONSISTENCY_CHANGELOG.md`](REPORT_AWS_CONSISTENCY_CHANGELOG.md).

**App Runner env + freeze + SMTP:** [`docs/APP_RUNNER_FYP_CHECKLIST.md`](docs/APP_RUNNER_FYP_CHECKLIST.md).

---

## Phase A — Diagnostics (last run results)

From **repo root** (`CDEaaS\CDEaaS`): copy [`.env.example`](.env.example) → `.env`, run [`run_backend.bat`](run_backend.bat) (or `uvicorn app.main:app` with root venv).

| Check | How | Result |
|-------|-----|--------|
| Backend | `http://127.0.0.1:8000/health` — JSON with `status` ok | Capture your last **200** response |
| S3 | `.\venv\Scripts\python.exe scripts\verify_s3_connection.py` | **OK** — bucket reachable |
| Frontend build | In `frontend`: `npm run build` | **Compiled successfully** |
| DB | `DATABASE_URL` in root `.env` (SQLite locally; production **Neon/RDS Postgres**) | Confirm on your machine |

Re-run this table before the demo if you change PC or `.env`.

**API URL (frontend):** [`frontend/src/services/api.js`](frontend/src/services/api.js) uses `process.env.REACT_APP_API_URL` when set, otherwise `http://127.0.0.1:8000`. Example: [`frontend/.env.example`](frontend/.env.example).

---

## Phase B — Smoke test (mark Pass/Fail)

Start the backend first, then the frontend (`npm start`). Test manually:

| # | Step | Pass/Fail | Notes / evidence |
|---|------|-----------|-------------------|
| 1 | Log in as normal **user** | | OTP: real email **or** **Get code (demo inbox — FYP)** on login screen |
| 2 | Log in as **admin** | | |
| 3 | **Upload** an encrypted file | | S3 object under `encrypted_files/{user_id}/{file_id}` |
| 4 | **List** files (user) | | |
| 5 | **Download / decrypt** using the existing OTP flow | | |
| 6 | (Optional) **Delete** a file from the UI if available | | DB + S3 stay consistent |

**Viva evidence:** tick the table, add **date**, and keep **screenshots**: `/health` (includes `smtp_configured`), login + OTP (demo inbox OK), upload, decrypt. Printable list: [`docs/VIVA_EVIDENCE_CHECKLIST.md`](docs/VIVA_EVIDENCE_CHECKLIST.md).

Common errors: `403 OTP...`, `404 Encrypted file blob not found` ⇒ DB vs S3 mismatch (see Phase C).

---

## Phase C — Back up DB and clean orphan metadata (row in DB, blob missing in S3)

1. **Back up** the database (e.g. local SQLite: copy `cdeaas.db` in repo root if you use it; Neon/RDS: use provider backup; MySQL: `mysqldump`).
2. **Dry-run** (no deletes):

   ```powershell
   cd "CDEaaS\CDEaaS"
   .\venv\Scripts\python.exe scripts\orphan_encrypted_files.py
   ```

3. Review the printed IDs.
4. **Delete** (only when sure):

   ```powershell
   .\venv\Scripts\python.exe scripts\orphan_encrypted_files.py --execute
   ```

The script deletes in FK order: `otp_verifications` → `access_requests` → `notifications` (where `reference_id` = `file_id`) → `encrypted_files`. **User/admin accounts are not touched.**

S3 helper: `object_exists()` in [`app/services/s3_service.py`](app/services/s3_service.py).

### Nuclear wipe (all file data — destructive)

Use this only when you intend to remove **every** encrypted file record, all related access requests / file-linked OTPs / matching notifications, **and** every S3 object under prefix `encrypted_files/`. **Users, audit logs, and security alerts are not deleted.** Back up the database first.

```powershell
cd "CDEaaS\CDEaaS"
.\venv\Scripts\python.exe scripts\wipe_all_encrypted_data.py
.\venv\Scripts\python.exe scripts\wipe_all_encrypted_data.py --execute
```

If S3 deletion fails partway, fix credentials or delete remaining keys in the AWS console. After `--execute`, run Phase B smoke tests (upload a new file).

---

## Pre-viva workspace cleanup (local leftovers only — keeps DB)

Use this before presentation to remove **cache-like junk** (not database content). The live app stores blobs in **S3**; any legacy local `encrypted_storage/*.enc` files are not used by the current code path.

**Artifact folder:** `pre_viva_cleanup_baseline_2026-03-26/` — SQLite snapshot (`cdeaas.db.backup` if the file existed), baseline counts, delete list, and `CLEANUP_EXECUTED.md`.

**Typical safe removals:** stray `*.enc` under an old `encrypted_storage/` folder (if it still exists), ad-hoc debug captures (`body*.txt`, `hdr.txt`, `debug.log`), and stale `frontend/build/` (then run `npm run build` again). If `npm run build` exits oddly on Windows, retry with `$env:CI='true'`.

---

## Phase D — AWS deploy (short)

**Step-by-step (domains, RDS, App Runner/ECS, CloudFront, DNS/TLS):** [`DEPLOY_AWS.md`](DEPLOY_AWS.md) · **Low-cost DB + App Runner:** [`docs/DEPLOY_NEON_APP_RUNNER.md`](docs/DEPLOY_NEON_APP_RUNNER.md) · **Registrar choice:** [`docs/REGISTRAR_AND_DOMAIN.md`](docs/REGISTRAR_AND_DOMAIN.md) · **Go-live smoke list:** [`GO_LIVE_SMOKE_CHECKLIST.md`](GO_LIVE_SMOKE_CHECKLIST.md) · **App Runner env freeze:** [`docs/APP_RUNNER_FYP_CHECKLIST.md`](docs/APP_RUNNER_FYP_CHECKLIST.md) · **Backend container:** [`Dockerfile`](Dockerfile).

1. **Backend:** run on App Runner or a VM/container with production env (mirror [`.env.example`](.env.example)): `DATABASE_URL` (**Neon or RDS PostgreSQL** recommended for FYP cost); **`AWS_*`, `AWS_BUCKET_NAME`, `AWS_REGION`** for **S3 blob storage**; **auth:** `DEV_MODE` and/or **Firebase Authentication (Admin SDK) variables**—**auth only**, not used for ciphertext storage.
2. **CORS:** set **`CDEAAS_CORS_ORIGINS`** (comma-separated frontend URLs) in production; leave unset for local dev (allows `*`).
3. **Frontend:** set `REACT_APP_API_URL=https://<api-host>`, then `npm run build`; host the `build/` folder via **nginx** or **Amazon S3 + CloudFront for static SPA assets** (separate concern from the **encrypted-files S3 bucket** unless you document one bucket with strict key prefixes).
4. **Repeat Phase B** (or [`GO_LIVE_SMOKE_CHECKLIST.md`](GO_LIVE_SMOKE_CHECKLIST.md)) against the public URL.

---

## Phase E — Viva demo script (5 steps)

1. **User login** — show auth / zero-knowledge story.
2. **Upload** — encrypt in the browser; show the object in the S3 console.
3. **File list** — metadata from API/DB.
4. **Decrypt** — OTP; plaintext only in the browser.
5. **Admin** — dashboard / audit **read-only**; admin cannot decrypt.

**Env var checklist (names only):** `DATABASE_URL` (Postgres e.g. Neon: `postgresql+psycopg2://...?sslmode=require`); `CDEAAS_CORS_ORIGINS` (production); `AWS_BUCKET_NAME`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (**S3 ciphertext store**); **`DEV_MODE`**, **`FIREBASE_CREDENTIALS`** / Firebase Admin settings (**authentication only** when not using dev mock tokens); `SMTP_EMAIL`, `SMTP_PASSWORD`, `SMTP_SERVER`, `SMTP_PORT` (optional; use [App Runner checklist](docs/APP_RUNNER_FYP_CHECKLIST.md) so SMTP vars **Save** with the service); `REACT_APP_API_URL` (frontend build—full `https://<id>.<region>.awsapprunner.com`, not `https.awsapprunner.com` alone). **Health check path:** `/health`.

**Screenshots (you capture):** User dashboard, Upload & Encrypt, My Files, Admin dashboard, Audit / security (as applicable).

---

## Zero-knowledge & access policy (viva wording)

- **Client-side encryption:** Files are encrypted in the browser before upload. The API stores ciphertext and non-secret metadata (e.g. IV, salt); it never receives the encryption password or plaintext.
- **Zero-knowledge (service provider):** The backend cannot decrypt user files. Approval and OTP gate *authorization* and blob download; they are not a substitute for knowing the password.
- **Access expiry vs. local copies:** Approved access and its **expiry time only control server-side actions** (e.g. downloading the encrypted blob or metadata). They do **not** delete or revoke a **plaintext file** the recipient already saved on their own device. **Protecting local copies is the user’s responsibility** after download.
- **Audit trail:** `CLIENT_DECRYPT_COMPLETE` is logged when the app confirms successful local decryption (no file content is sent); this complements `ENCRYPTED_DOWNLOAD` / `ACCESS_DOWNLOAD`, which reflect encrypted-blob download.

---

## Quick run reference

See [`README.md`](README.md): backend port **8000**, frontend **3000**.
