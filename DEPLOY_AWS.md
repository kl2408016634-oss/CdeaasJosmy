# Deploy CDEaaS — AWS pieces + Render API

Typical FYP layout: **FastAPI on [Render](https://render.com)** (see [`docs/DEPLOY_NEON_RENDER.md`](docs/DEPLOY_NEON_RENDER.md)), **Neon Postgres**, **S3** for encrypted blobs, **static frontend** on S3 + CloudFront (optional).

## 1) Resources

| Resource | Purpose |
|----------|---------|
| **Neon** (or RDS) | Production Postgres — `DATABASE_URL` |
| **S3** bucket | Encrypted file blobs |
| **IAM user or role** | S3 access from your API (keys or role, depending on host) |
| **Render** (or similar) | Run FastAPI — not an AWS product |
| **S3 + CloudFront** | Host `npm run build` static files (optional) |
| **ACM certificates** | HTTPS for CloudFront (us-east-1) if using custom domain |

**Mental model**

```text
Browser → CloudFront (React) → S3
Browser → https://your-api.onrender.com → FastAPI → Neon + S3
```

## 2) Database

Use **Neon** for low cost — same `DATABASE_URL` pattern; see [`docs/DEPLOY_NEON_RENDER.md`](docs/DEPLOY_NEON_RENDER.md).

**RDS option:** build `DATABASE_URL`, lock security group to your API host only.

## 3) Backend (Render)

1. Connect GitHub repo, **Start command:** `python3 -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
2. Set env: `DATABASE_URL`, `AWS_BUCKET_NAME`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `CDEAAS_CORS_ORIGINS`, `RESEND_API_KEY` (or SMTP), `DEV_MODE`, `FIREBASE_CREDENTIALS` as needed — see [`.env.example`](.env.example).
3. Health check: `GET /health`

## 4) Frontend static hosting (AWS)

1. `cd frontend` → set `REACT_APP_API_URL` to your **Render** URL → `npm run build`.
2. Upload `frontend/build/**` to S3 + CloudFront (SPA: 403/404 → `index.html`).

## 5) Domain + TLS

Point DNS (Cloudflare / Namecheap / Route 53): frontend → CloudFront; optional API subdomain → Render custom domain per their docs.

## 6) CORS

Set `CDEAAS_CORS_ORIGINS` to your real `https://...` origins.

## 7) Cost

Billing alerts in AWS; Render free tier may sleep when idle.

## 8) References

- Neon + Render: [`docs/DEPLOY_NEON_RENDER.md`](docs/DEPLOY_NEON_RENDER.md)  
- Env template: [`.env.example`](.env.example)  
- E-mail: [`docs/EMAIL_PRODUCTION.md`](docs/EMAIL_PRODUCTION.md)
