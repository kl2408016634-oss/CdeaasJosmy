# Cleanup executed (2026-03-26)

- Removed all `backend/encrypted_storage/*.enc` (legacy local blobs; app uses S3).
- Removed `backend/body.txt`, `hdr.txt`, `body_admin.txt`, `body_files.txt`, `debug.log`.
- Removed `frontend/build/` (rebuild with `npm run build` before demo or deploy).

Post-check: `encrypted_storage` file count = 0; `frontend/build` absent until rebuild.

## Smoke checks (automated)

- Backend: `python -c "from app.main import app"` — **OK** (imports FastAPI app).
- Frontend: `npm run build` — **OK** after retry with `$env:CI='true'` (first attempt exited early on this machine).
