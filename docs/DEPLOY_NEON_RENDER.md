# Panduan konfigurasi backend di Render

Backend rasmi: repo **`cdeaas-backend`**, root ada **`requirements.txt`** dan folder **`app/`**.

---

## Sebelum mula

Sediakan (luar Render):

| Perkara | Di mana |
|--------|---------|
| Akaun **GitHub** dengan repo backend sudah push | GitHub |
| **Neon** — `DATABASE_URL` (Postgres) | [neon.tech](https://neon.tech) |
| **AWS S3** — bucket + IAM access key (upload fail terenkripsi) | AWS Console |
| **Resend** — `RESEND_API_KEY` (e-mel OTP) — pilihan tetapi disyorkan | [resend.com](https://resend.com) |
| URL **frontend** production (untuk CORS), contoh `https://domainanda.com` | — |

---

## 1. Daftar & sambung GitHub

1. Buka [dashboard.render.com](https://dashboard.render.com) → daftar / log masuk.
2. **Account Settings** → **Git Provider** → **Connect** GitHub → authorize Render (pilih repo `cdeaas-backend` atau “All repositories”).

---

## 2. Cipta Web Service

1. **Dashboard** → **New +** → **Web Service**.
2. **Connect repository** → pilih **`cdeaas-backend`** (organisasi/akaun anda).
3. Isi medan asas:

| Medan | Nilai |
|-------|--------|
| **Name** | Contoh: `cdeaas-api` (akan jadi subdomain `cdeaas-api.onrender.com`) |
| **Region** | Pilih yang terdekat (contoh Singapore jika ada) |
| **Branch** | `main` |
| **Root Directory** | *(kosongkan)* — kod di root repo |
| **Runtime** | **Python 3** |

4. **Build & deploy**

| Medan | Nilai |
|-------|--------|
| **Build Command** | `pip install -r requirements.txt` |
| **Start Command** | `python3 -m uvicorn app.main:app --host 0.0.0.0 --port $PORT` |

> Render set pembolehubah **`PORT`** sendiri — **wajib** guna `$PORT` dalam start command.

5. **Instance type** — Free tier OK untuk demo (servis **tidur** bila idle ~15 min; request pertama selepas itu lambat ~30–60s).

6. **Advanced** (optional tetapi elok):

| Tetapan | Cadangan |
|---------|----------|
| **Health Check Path** | `/health` |

7. Klik **Create Web Service** — build pertama akan mula.

---

## 3. Environment variables (penting)

Selepas servis dicipta: **Environment** → **Add Environment Variable** — tambah **satu per satu** (nama **mesti sama** seperti di bawah).

### Wajib untuk app production

| Key | Value (contoh / nota) |
|-----|------------------------|
| `DATABASE_URL` | URL Neon penuh. Backend terima `postgresql://` atau `postgresql+psycopg2://`; pastikan `sslmode=require` jika Neon perlukan. |
| `AWS_BUCKET_NAME` | Nama bucket S3 (tanpa `s3://`) |
| `AWS_REGION` | Contoh `ap-southeast-1` |
| `AWS_ACCESS_KEY_ID` | Access key IAM |
| `AWS_SECRET_ACCESS_KEY` | Secret key IAM |
| `CDEAAS_CORS_ORIGINS` | Asal frontend, dipisahkan koma, **tiada slash** di hujung path: `https://domainanda.com,https://www.domainanda.com` |

### E-mel (pilih satu)

| Key | Value |
|-----|--------|
| `RESEND_API_KEY` | `re_...` dari Resend *(disyorkan)* |
| `RESEND_FROM` | *(pilihan)* — jika kosong, kod guna default trial Resend |

*Atau SMTP:* `SMTP_EMAIL`, `SMTP_PASSWORD` (+ optional `SMTP_SERVER`, `SMTP_PORT`).

### Firebase & mod pembangunan

| Key | Value |
|-----|--------|
| `DEV_MODE` | `true` — mudahkan ujian tanpa fail Firebase di cloud; **`false`** untuk production + verify token Firebase sebenar. |
| `FIREBASE_CREDENTIALS` | Laluan ke JSON service account **dalam container** — biasanya perlu **Secret File** atau env berbilang baris mengikut [dokumen Render](https://render.com/docs). Untuk FYP, kerap kekal `DEV_MODE=true` sehingga setup Firebase siap. |

Selepas tambah env → **Save** — Render akan **redeploy** automatik.

---

## 4. Selepas deploy

1. **Overview** → salin **URL** (contoh `https://cdeaas-api.onrender.com`).
2. Uji dalam browser: `https://URL-ANDA/health` → patut JSON dengan `"status":"ok"`, `"smtp_configured": true` jika `RESEND_API_KEY` ada.
3. **Logs** → semak error (DB, S3, import).

---

## 5. Frontend (React)

Dalam folder `frontend`, sebelum `npm run build`:

```env
REACT_APP_API_URL=https://URL-ANDA.onrender.com
```

Tanpa `/` di hujung. Build semula dan deploy statik (S3/Netlify/dll.).

---

## 6. Masalah biasa

| Gejala | Tindakan |
|--------|----------|
| 502 / timeout pertama | Free tier “sleep” — tunggu ~1 min, refresh. |
| CORS error di browser | Semak `CDEAAS_CORS_ORIGINS` **tepat** sama dengan URL di bar alamat (http vs https, www vs non-www). |
| `smtp_configured: false` | Pastikan `RESEND_API_KEY` dalam Environment **Runtime**, redeploy selesai. Lihat [`EMAIL_PRODUCTION.md`](EMAIL_PRODUCTION.md). |
| S3 503 | Semak `AWS_*` dan bucket policy / region. |

---

## Rujukan

- Semua nama env: [`.env.example`](../.env.example)  
- E-mel: [`EMAIL_PRODUCTION.md`](EMAIL_PRODUCTION.md), [`RESEND_QUICKSTART.md`](RESEND_QUICKSTART.md)  
- AWS S3 + CloudFront frontend: [`DEPLOY_AWS.md`](../DEPLOY_AWS.md)
