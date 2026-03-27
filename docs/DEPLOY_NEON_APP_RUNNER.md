# Deploy with Neon PostgreSQL + AWS App Runner (low-cost)

Use this path when **AWS RDS is too expensive** or awkward for a small instance. The app code stays the same: only **`DATABASE_URL`** and where you run the API change.

**App Runner:** keep **one** configuration approach (e.g. [`apprunner.yaml`](../apprunner.yaml) from repo root). Set **environment variables** in the console and **Save + deploy** — avoid repeatedly switching between “configuration file” and “configure all here” so values are not lost. Optional SMTP: `SMTP_EMAIL`, `SMTP_PASSWORD` (Gmail App Password), `SMTP_SERVER`, `SMTP_PORT`.

**Mental model**

```text
Browser → your frontend host (e.g. S3 + CloudFront)
Browser → App Runner (FastAPI) → Neon PostgreSQL (metadata) + Amazon S3 (ciphertext)
```

---

## 1) Create Neon (you do this in the Neon console)

1. Sign up / log in at [Neon](https://neon.tech).
2. **Create a project** (any name, e.g. `cdeaas`).
3. Create or select a database named **`cdeaas`** (or note the default DB name Neon shows).
4. Open **Connection details** and copy the **PostgreSQL** connection string.

Neon usually shows a URI like:

```text
postgresql://USER:PASSWORD@HOST/neondb?sslmode=require
```

---

## 2) Build `DATABASE_URL` for this backend

This project uses **SQLAlchemy** with the **`psycopg2`** driver (see [requirements.txt](../requirements.txt) at repo root).

1. Change the scheme from `postgresql://` to **`postgresql+psycopg2://`**.
2. Keep **`sslmode=require`** (Neon expects TLS). Append it if missing:  
   `?sslmode=require` or `&sslmode=require` if the URL already has `?`.
3. **URL-encode** the password if it contains `@`, `#`, `!`, `/`, etc.  
   Example: `!` → `%21`, `@` → `%40`.

**Example (password is plain ASCII, no special chars):**

```text
postgresql+psycopg2://cdeaas_admin:YourPasswordHere@ep-cool-123.ap-southeast-1.aws.neon.tech/cdeaas?sslmode=require
```

**Do not** paste real passwords into git or screenshots for your report; redact in evidence.

---

## 3) First connection: tables

On startup, the API runs `Base.metadata.create_all(...)` ([app/main.py](../app/main.py)).  
A **fresh** Neon database will get tables automatically on the **first successful deploy** (or first local run with `DATABASE_URL` pointing at Neon).

If you already had data in SQLite/MySQL and need to **migrate** rows, that is a separate one-off step (export/import or manual); for a fresh cloud demo, an empty Neon DB is enough.

---

## 4) AWS App Runner — environment variables

In the App Runner service → **Configuration** → **Environment variables**, set at least:

| Name | Purpose |
|------|---------|
| `DATABASE_URL` | Neon URL as in section 2 |
| `AWS_BUCKET_NAME` | S3 bucket for encrypted blobs |
| `AWS_REGION` | Same region as the bucket |
| `AWS_ACCESS_KEY_ID` | IAM user key with S3 access to that bucket |
| `AWS_SECRET_ACCESS_KEY` | Matching secret |
| `CDEAAS_CORS_ORIGINS` | Comma-separated frontend origins, e.g. `https://www.example.com,https://example.com` |
| `DEV_MODE` | `false` for production Firebase behaviour |

Add any other vars your deployment already uses (`SMTP_*`, Firebase credentials, etc.) — see [.env.example](../.env.example) at repo root.

**Health check:** set path to **`/health`** (returns 200 for load balancer probes).

Save and **deploy** (or wait for automatic redeploy after env update).

---

## 5) Verify after deploy

1. `GET https://<your-app-runner-url>/health` → **200** (JSON includes `smtp_configured` when SMTP env vars are present)
2. `GET https://<your-app-runner-url>/` → JSON with `status: running` (if your root route is unchanged)
3. Manually test login (OTP / demo inbox), upload, and decrypt in the app against that URL

---

## 6) Rollback

Keep a copy of the old `DATABASE_URL` before changing it. If Neon misconfigured, restore the previous value in App Runner and redeploy.

---

## 7) What to tell your examiner

- **Relational data:** **PostgreSQL**, hosted on **Neon** (managed cloud database).
- **Files (ciphertext):** **Amazon S3** — not the same as the database.
- **API:** **AWS App Runner** (or whatever compute you use).

This keeps the architecture diagram simple: **React → API → DB + S3**.
