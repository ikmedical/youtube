@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist client_secret.json (
  echo Put the Google OAuth client file here as client_secret.json first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pc_clip.main google-setup client_secret.json
pause
