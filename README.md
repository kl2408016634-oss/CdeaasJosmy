# CDEaaS – How to run

The app has **two parts**. Both must be running for the frontend to work (avoids `net::ERR_CONNECTION_REFUSED` to `127.0.0.1:8000`).

## Canonical backend code (GitHub & App Runner)

**Source of truth for the API** is the **`app/` folder at this repo root** (same tree AWS App Runner builds from when **Source directory** is `/`). Edit **`CDEaaS\CDEaaS\app\`**, commit from **repo root**, and push—**not** only the nested `CDEaaS\CDEaaS\backend\app\` copy (that folder can drift and confuse).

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

**Legacy path** (nested `backend\` folder only—use only if your venv still lives there):

```powershell
cd "CDEaaS\CDEaaS\backend"
.\run_backend.bat
```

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

**Production API (App Runner default domain, no custom DNS):** `https://8jpfngjww3.us-east-1.awsapprunner.com` — use as `REACT_APP_API_URL` until `api.josmycdeaas.me` is fully validated. **Freeze:** after a working deploy, avoid changing App Runner build/start commands before viva.

**Demo / settle / viva:** See [`FYP_SETTLE_PACK.md`](FYP_SETTLE_PACK.md) (smoke checklist, S3–DB orphan script, deploy notes, pre-viva local cleanup).

**App Runner freeze + env + SMTP (FYP):** [`docs/APP_RUNNER_FYP_CHECKLIST.md`](docs/APP_RUNNER_FYP_CHECKLIST.md).

**Cloud deploy (Neon Postgres + App Runner, low cost):** [`docs/DEPLOY_NEON_APP_RUNNER.md`](docs/DEPLOY_NEON_APP_RUNNER.md) · Full AWS map: [`DEPLOY_AWS.md`](DEPLOY_AWS.md).

**Thesis/report wording (AWS-aligned, English):** Paste-up sections for Abstract, Introduction, and Architecture are in [`FYP_REPORT_CORE_SECTIONS_EN.md`](FYP_REPORT_CORE_SECTIONS_EN.md) so documentation matches **Amazon S3** for storage and **optional Firebase Authentication only** (not Firebase Cloud Storage).

**Local leftovers:** Legacy encrypted blobs in `backend/encrypted_storage/` are not used when S3 is configured; see the settle pack for a safe cleanup checklist and the `pre_viva_cleanup_baseline_2026-03-26/` folder for the last documented run.

**Repo hygiene:** The nested `backend/` folder is **not tracked by Git** (see `.gitignore`)—it was a duplicate tree that caused confusing `modified: backend` status. Use **`app/` at repo root** for all backend edits and deploys; you may keep a local `backend/` copy for an old venv or `.env` only.
