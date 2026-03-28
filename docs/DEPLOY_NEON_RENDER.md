# Deploy backend: Neon + Render

Recommended FYP path: **API on [Render](https://render.com)** (Web Service), **database on [Neon](https://neon.tech)** (Postgres). AWS **S3** stays for encrypted blobs (same `AWS_*` env vars).

## 1. Neon

1. Create a Postgres database → copy **`DATABASE_URL`** (use `postgresql+psycopg2://...` style; Neon console may give `postgresql://` — the backend normalizes it — add `?sslmode=require` if needed).
2. Paste into Render **Environment** as `DATABASE_URL`.

## 2. Render Web Service

1. [Render Dashboard](https://dashboard.render.com) → **New** → **Web Service** → connect **`cdeaas-backend`** repo, branch **`main`**, root **`/`**.
2. **Runtime:** Python 3.
3. **Build command:** `pip install -r requirements.txt`
4. **Start command:**  
   `python3 -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`  
   (Render sets **`PORT`** automatically.)
5. **Environment** — copy names from [`.env.example`](../.env.example): at minimum `DATABASE_URL`, `RESEND_API_KEY` (or SMTP), `AWS_BUCKET_NAME`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `CDEAAS_CORS_ORIGINS`. For production Firebase: `DEV_MODE=false` and `FIREBASE_CREDENTIALS` (mount secret / add file per Render docs).
6. Deploy → copy service **URL** (e.g. `https://xxx.onrender.com`).
7. Frontend: set `REACT_APP_API_URL` to that URL before `npm run build`.

## 3. Free tier note

Render free web services **sleep** after idle. First request after sleep may take ~30–60s. Wake the service before a demo.

## See also

- E-mail env: [`EMAIL_PRODUCTION.md`](EMAIL_PRODUCTION.md)  
- Resend quickstart: [`RESEND_QUICKSTART.md`](RESEND_QUICKSTART.md)  
- Full AWS (S3, CloudFront frontend): [`DEPLOY_AWS.md`](../DEPLOY_AWS.md)
