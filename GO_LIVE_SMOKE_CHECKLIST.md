# Go-live smoke checklist (production)

Run these **after** DNS and HTTPS work from a normal browser (not only localhost). Tick boxes for your viva evidence.

**App Runner (env + freeze + SMTP):** [`docs/APP_RUNNER_FYP_CHECKLIST.md`](docs/APP_RUNNER_FYP_CHECKLIST.md).

## Environment sanity

- [ ] Frontend built with `REACT_APP_API_URL=https://<full-app-runner-host>.<region>.awsapprunner.com` or `https://api.<your-domain>` (no trailing slash; never `https://awsapprunner.com` alone).
- [ ] Backend has `CDEAAS_CORS_ORIGINS` listing exact frontend URLs (`https://www...`, `https://...`).
- [ ] `DEV_MODE=false` on backend if using real Firebase verification.
- [ ] `DATABASE_URL` points to **managed PostgreSQL** (e.g. **Neon** or **RDS**), not a local SQLite file.
- [ ] S3: `AWS_BUCKET_NAME`, region, and credentials (or IAM role) valid.

## API / infrastructure

- [ ] `GET https://api.<your-domain>/health` returns **200** (platform health).
- [ ] `GET https://api.<your-domain>/` returns JSON `status: running`.
- [ ] `GET https://api.<your-domain>/docs` loads (optional but useful in viva).

## Auth & security flows (do not change OTP/crypto logic — only verify)

- [ ] Register or login works; token stored; page refresh still authenticated.
- [ ] Logout clears token and protects routes.
- [ ] OTP path still works end-to-end (use **Get code (demo inbox — FYP)** on the login OTP screen if real email is unreliable).

## Files (encrypted upload pipeline)

- [ ] Upload encrypted file succeeds; appears in app list.
- [ ] Download/decrypt flow works in browser.
- [ ] Delete (if applicable) updates UI and storage.

## Admin / email / notifications (if you demo them)

- [ ] Admin login and one admin-only view loads.
- [ ] Simulated inbox or SMTP email behaves as in your design doc.

## Error visibility

- [ ] Invalid login shows a clear message (not N/C OR blank).
- [ ] With wrong API URL, you get a visible network/error state (proves frontend points to prod).

## Optional hardening checks

- [ ] HTTP → HTTPS redirect on frontend and API.
- [ ] Database not unnecessarily public (Neon: use console network settings; RDS: no `0.0.0.0/0` long-term).

Record **date**, **URLs**, and **one screenshot** of success + **one** of DB/S3 config (redact secrets) for the FYP report.
