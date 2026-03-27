@echo off
cd /d "%~dp0"
if not exist ".env" (
  if exist ".env.example" echo [CDEaaS] No .env file — copy .env.example to .env and set AWS_* values for S3.
)
echo Starting CDEaaS backend on http://127.0.0.1:8000
echo (No --reload: avoids stale workers on Windows. For auto-reload add --reload to the uvicorn line.)
if exist "venv\Scripts\python.exe" (
  venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
) else (
  echo No venv found. Run: python -m venv venv   then   venv\Scripts\pip install uvicorn fastapi
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
)
