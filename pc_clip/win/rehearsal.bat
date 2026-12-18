@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Fills the upload form for account 1 but does NOT press the final register button
".venv\Scripts\python.exe" -m pc_clip.main run --now --no-submit --accounts 1
pause
