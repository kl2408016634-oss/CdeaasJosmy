# Pre-viva cleanup baseline (2026-03-26)

## Database snapshot

- **SQLite:** `backend/cdeaas.db` was copied to `cdeaas.db.backup` in this folder (if the file existed at cleanup time).
- **MySQL/other:** If `DATABASE_URL` points to a remote DB, this folder does not contain a DB dump; use your host’s backup tools if needed.

## Pre-cleanup counts (recorded)

| Location | Count / note |
|----------|----------------|
| `backend/encrypted_storage/` | 38 `*.enc` files (legacy local blobs; app uses S3 keys only) |
| `frontend/build/` | 16 files (stale production build; safe to remove before `npm run build`) |
| Debug captures in `backend/` | `body.txt`, `hdr.txt`, `body_admin.txt`, `body_files.txt`, `debug.log` |

## App storage reference (for safety)

- Upload/download use **`storage_path`** like `encrypted_files/{user_id}/{file_id}` on **Amazon S3** (encrypted blobs). **Firebase Cloud Storage is not used** for these objects. Legacy `backend/encrypted_storage/*.enc` files are not part of the active path when S3 is configured.

## Next steps

See `CANDIDATE_DELETE_LIST.md` in this folder for the exact paths removed during cleanup.
