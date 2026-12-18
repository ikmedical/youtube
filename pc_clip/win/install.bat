@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/4] Python check
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
  echo Python not found. Installing Python 3.12 with winget...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  ) else (
    echo Python install finished. Please close this window and run install.bat again.
    pause
    exit /b 1
  )
)
echo [2/4] Creating .venv
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements-pc.txt
if errorlevel 1 (
  echo pip install failed.
  pause
  exit /b 1
)
echo [3/4] config.env
if not exist config.env copy config.env.example config.env >nul
echo [4/4] Daily task (11:45, waits until 12:00 inside the program)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$a=New-ScheduledTaskAction -Execute '%~dp0run.bat' -WorkingDirectory '%~dp0'; $t=New-ScheduledTaskTrigger -Daily -At 11:45; $s=New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2); Register-ScheduledTask -TaskName 'NaverClipUpload' -Action $a -Trigger $t -Settings $s -Force | Out-Null"
if errorlevel 1 (echo Task registration failed.) else (echo Task 'NaverClipUpload' registered.)
echo.
echo Done. Next: google_setup.bat, login1.bat, login2.bat
pause
