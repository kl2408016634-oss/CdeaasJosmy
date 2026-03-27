@echo off
echo ============================================
echo   CDEaaS - Cloud Data Encryption as a Service
echo ============================================
echo.
echo Starting Backend (FastAPI) on port 8000...
start "CDEaaS Backend" cmd /k "cd /d %~dp0backend && C:\Python314\python.exe -m uvicorn app.main:app --reload --reload-dir app --port 8000"
echo Starting Frontend (React) on port 3000...
start "CDEaaS Frontend" cmd /k "cd /d %~dp0frontend && npm start"
echo.
echo Both servers are starting...
echo   Backend:  http://localhost:8000
echo   Frontend: http://localhost:3000
echo   API Docs: http://localhost:8000/docs
echo.
echo You can close this window.
pause
