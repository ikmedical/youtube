@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Real upload of today's short right now (both accounts)
".venv\Scripts\python.exe" -m pc_clip.main run --now
pause
