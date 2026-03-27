# Candidate delete list (runtime leftovers only)

All paths relative to project root: `CDEaaS/CDEaaS/`.

## 1. Legacy local encrypted blobs (not used by current S3 flow)

`backend/encrypted_storage/*.enc` — 38 files at inventory time.

## 2. Ad-hoc debug / HTTP capture files

- `backend/body.txt`
- `backend/hdr.txt`
- `backend/body_admin.txt`
- `backend/body_files.txt`
- `backend/debug.log`

## 3. Stale frontend build (regenerated with `npm run build`)

- Entire directory: `frontend/build/`

## Not deleted (by design)

- Source code, `node_modules`, `venv`, `.env`, requirements, migrations, docs
- Database contents (no wipe)
- `backend/cdeaas.db` (live file; only copied to snapshot backup if present)
