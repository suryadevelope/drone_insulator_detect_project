@echo off
rem Launch with the project venv ONLY (never the global Python).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [.venv not found] Creating it...
  python -m venv .venv
  .venv\Scripts\pip.exe install -r requirements.txt
)
.venv\Scripts\python.exe main.py %*
