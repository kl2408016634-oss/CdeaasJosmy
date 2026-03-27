# Deploy CDEaaS on AWS (custom domain + HTTPS)

This guide matches the project plan: **managed backend**, **managed DB**, **S3** for files, **static frontend** on S3 + CloudFront. Adjust sizes to control cost.

## 1) AWS resources to create

| Resource | Purpose |
|----------|---------|
| **RDS** (PostgreSQL or MySQL) *or* **Neon** (PostgreSQL) | Production database (replace local SQLite). For low-cost FYP demos, prefer **[docs/DEPLOY_NEON_APP_RUNNER.md](docs/DEPLOY_NEON_APP_RUNNER.md)**. |
| **S3** bucket | Encrypted file blobs (you may already use this locally) |
| **IAM user or role** | S3 access from App Runner / ECS |
| **App Runner** *or* **ECS Fargate** | Run the FastAPI container ([Dockerfile](Dockerfile) at repo root) |
| **S3 + CloudFront** | Host `npm run build` static files |
| **ACM certificates** | HTTPS in **us-east-1** for CloudFront; in your API region for custom domain on App Runner (if used) |

**Simple mental model**

```text
Browser → CloudFront (React) → S3
Browser → api.yourdomain.com → App Runner (FastAPI) → RDS + S3
```

## 2) Database

**Cost-friendly option:** use **Neon PostgreSQL** instead of RDS — same SQL + `DATABASE_URL` pattern; see [docs/DEPLOY_NEON_APP_RUNNER.md](docs/DEPLOY_NEON_APP_RUNNER.md).

**RDS option (full AWS):**

1. Create RDS **PostgreSQL** (or MySQL) with a strong master password.
2. Note **endpoint**, **port**, **database name**, **username**.
3. Build **`DATABASE_URL`** (examples):

   - PostgreSQL:  
     `postgresql+psycopg2://USER:PASSWORD@HOST:5432/DBNAME`
   - MySQL (PyMySQL):  
     `mysql+pymysql://USER:PASSWORD@HOST:3306/DBNAME`

4. Ensure RDS security group allows inbound **only** from your backend service security group (or App Runner connector / VPC setup). Do not expose RDS to `0.0.0.0/0`.

## 3) Backend container

1. Build and push the image from **repo root** (Dockerfile at root; same layout as App Runner source `/`).
2. In **App Runner** (example): create service from container image, set port **8000**.
3. Environment variables (minimum):

   - `DATABASE_URL` — from step 2  
   - `AWS_BUCKET_NAME`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (or use an **IAM role** instead of keys if your runtime supports it)  
   - `CDEAAS_CORS_ORIGINS` — comma-separated **exact** frontend origins, e.g.  
     `https://www.yourdomain.com,https://yourdomain.com`  
   - `DEV_MODE` — set to `false` for production Firebase verification  
   - Existing app vars: Firebase, SMTP, etc. (see [.env.example](.env.example) at repo root)

4. Health check: use `GET /health` (recommended) or `GET /` or `GET /docs`.

## 4) Frontend static hosting

1. On your PC:

   ```bash
   cd frontend
   # Windows PowerShell: copy .env.example to .env and set:
   # REACT_APP_API_URL=https://api.yourdomain.com
   npm run build
   ```

2. Upload `frontend/build/**` to an S3 bucket configured for **static website** or **private bucket + CloudFront origin** (preferred).
3. Create **CloudFront** distribution with default root object `index.html`.
4. For SPA routing: set custom error response **403/404 → `/index.html`** with HTTP 200 (so React routes work).

## 5) Connect domain + TLS (DNS)

1. In **ACM**, request certificates:
   - **us-east-1**: for `www.yourdomain.com` and/or `yourdomain.com` (CloudFront).
   - **API region**: for `api.yourdomain.com` if your load balancer / App Runner custom domain requires it.
2. In **Cloudflare**, **Namecheap**, or Route 53 DNS:
   - **Frontend:** `CNAME` `www` → CloudFront domain name (or ALIAS at root if supported).
   - **API:** `CNAME` `api` → your App Runner / load balancer hostname (as shown in AWS console).
3. Enforce **HTTPS only** (redirect HTTP → HTTPS) on CloudFront and the API edge.

## 6) CORS

With `CDEAAS_CORS_ORIGINS` set, the API allows only your real site origins. Leave unset locally for open dev (`*`).

## 7) Cost control

- Start with smallest RDS + App Runner / Fargate CPU you can tolerate for demo.
- Turn on **billing alerts** in AWS.
- Delete unused preview environments and old images.

## 8) References in this repo

- Env template: [.env.example](.env.example)  
- Neon + App Runner: [docs/DEPLOY_NEON_APP_RUNNER.md](docs/DEPLOY_NEON_APP_RUNNER.md)  
- Registrar notes: [docs/REGISTRAR_AND_DOMAIN.md](docs/REGISTRAR_AND_DOMAIN.md)
