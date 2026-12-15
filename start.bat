@echo off
cd /d "%~dp0\backend"
"%~dp0\.venv\Scripts\uvicorn.exe" app.main:app --host 0.0.0.0 --port 5000
