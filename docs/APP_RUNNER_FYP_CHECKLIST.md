# App Runner — FYP checklist (freeze + env + email)

Use this so **deploy stays predictable** before viva. Do not edit [`apprunner.yaml`](../apprunner.yaml) or flip configuration sources once things work.

## 1. One configuration story

| Choose | Action |
|--------|--------|
| **Configuration file** | Keep **“Use a configuration file”**; App Runner reads [`apprunner.yaml`](../apprunner.yaml) from repo **root** (`Source directory: /`). |
| Build / start | Do **not** switch to **“Configure all settings here”** unless you must fix a broken deploy—switching back and forth can make console changes hard to reason about. |

**After a green deploy:** avoid changing build command, start command, runtime, or port until after viva.

## 2. Environment variables (console — add once, Save, deploy)

Copy names from [`.env.example`](../.env.example). Typical production set:

| Variable | Notes |
|----------|--------|
| `DATABASE_URL` | Postgres (e.g. Neon): include `?sslmode=require`; URL-encode special chars in password. |
| `CDEAAS_CORS_ORIGINS` | Exact frontend origins, comma-separated, **no** trailing slash / path (e.g. `https://app.example.com,http://localhost:3000`). |
| `AWS_BUCKET_NAME`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | S3 bucket for ciphertext. |
| `DEV_MODE` | `false` for real Firebase verification in production. |
| `FIREBASE_CREDENTIALS` | Path or JSON per your setup (see main docs). |

## 3. Email (SMTP) — add so it **stays** (optional for demo)

Real OTP email is optional; login also supports **demo inbox** on the OTP screen (`Get code (demo inbox — FYP)`).

**Checklist — add all four names** (App Runner → service → **Configure / Edit configuration** → **Environment variables**):

| # | Name | Value hint |
|---|------|------------|
| 1 | `SMTP_EMAIL` | Sender Gmail (e.g. `yourproject@gmail.com`) |
| 2 | `SMTP_PASSWORD` | **App Password** (16 chars), not normal password |
| 3 | `SMTP_SERVER` | `smtp.gmail.com` |
| 4 | `SMTP_PORT` | `587` (type as number if the UI offers a numeric field) |

Then:

1. **Save** the configuration and **Deploy**; wait until status is **Running** (not only “Saved”).
2. Open **Configuration** again and confirm **all four rows** still appear (names are not empty after refresh—this is how you know they “stuck”).
3. **`GET /health`** on your service URL. Response includes **`smtp_configured`**:
   - `true` → both `SMTP_EMAIL` and `SMTP_PASSWORD` reached the process (still try a real login for `[EMAIL] OTP sent` in logs if mail is blocked).
   - `false` → vars missing, typo in names, or empty values; fix and redeploy.

4. Optional: **Logs** after login → `[EMAIL] OTP sent to ...` or `[EMAIL ERROR] ...` / `[EMAIL] SMTP not configured ...`.

If variables disappear after a deploy: you may have recreated the service or changed configuration source in a way that reset runtime; re-add only the variable **names** and values (never commit secrets to Git).

## 4. Quick verification

- `GET https://<your-service-url>/health` → JSON with `"status": "ok"` and `"smtp_configured": true|false`.
- Browser: login → OTP step → use demo inbox button **or** real inbox if SMTP works.

See also: [`GO_LIVE_SMOKE_CHECKLIST.md`](../GO_LIVE_SMOKE_CHECKLIST.md), [`FYP_SETTLE_PACK.md`](../FYP_SETTLE_PACK.md).
