# CDEaaS – How to run

The app has **two parts**. Both must be running for the frontend to work (avoids `net::ERR_CONNECTION_REFUSED` to `127.0.0.1:8000`).

## Canonical backend code (GitHub & App Runner)

**Source of truth for the API** is the **`app/` folder at this repo root** (same tree AWS App Runner builds from when **Source directory** is `/`). Edit here, commit from **repo root**, and push.

## 1. Start the backend (API on port 8000)

**Preferred — repo root** (matches production layout):

```powershell
cd "CDEaaS\CDEaaS"
copy .env.example .env
# Edit .env with your DATABASE_URL / AWS_* / etc., then:
.\run_backend.bat
```

Or manually with a venv at **repo root**:

```powershell
cd "CDEaaS\CDEaaS"
.\venv\Scripts\activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**One `venv` at repo root:** if `.\venv\` does not exist yet, run `python -m venv venv` then `.\venv\Scripts\pip install -r requirements.txt` once.

Leave this terminal open. You should see the API running at **http://127.0.0.1:8000** (`GET /health` returns a small JSON status).

## 2. Start the frontend (React on port 3000)

In a **second** terminal:

```powershell
cd "CDEaaS\CDEaaS\frontend"
npm install
npm start
```

Browser will open **http://localhost:3000**. Login and API calls will work because the backend is running on port 8000.

---

**Summary:** Run the backend first (port 8000), then the frontend (port 3000). Locally the API base URL defaults to `http://127.0.0.1:8000` (see `frontend/src/services/api.js`). For a production build, set `REACT_APP_API_URL` in `frontend/.env` before `npm run build` (see `frontend/.env.example`).

**App Runner:** use [`apprunner.yaml`](apprunner.yaml) at repo root (or set build/start in the console); set environment variables in the AWS console (see [`.env.example`](.env.example)). **`GET /health`** → `smtp_configured` is `true` when **`RESEND_API_KEY`** is set (Resend, recommended) or when **`SMTP_EMAIL`** + **`SMTP_PASSWORD`** are set (Gmail SMTP). Quick steps: [`docs/RESEND_QUICKSTART.md`](docs/RESEND_QUICKSTART.md).

**Deploy (Neon + App Runner):** [`docs/DEPLOY_NEON_APP_RUNNER.md`](docs/DEPLOY_NEON_APP_RUNNER.md) · **Full AWS map:** [`DEPLOY_AWS.md`](DEPLOY_AWS.md).

**Repo hygiene:** Only **`app/`** at repo root holds the Python API (same as GitHub / App Runner).
