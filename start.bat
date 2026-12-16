@echo off
setlocal
cd /d "%~dp0"
title BronChecker

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo  BronChecker is nog niet geinstalleerd. Dubbelklik eerst op setup.bat.
  echo.
  pause
  exit /b 1
)

echo.
echo  BronChecker wordt gestart. De AI-modellen laden even (ongeveer 10 tot 30 seconden).
echo  De browser opent vanzelf zodra het klaar is. Sluit dit venster om de app te stoppen.
echo.

rem Browser openen zodra de server antwoordt
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 120;$i++){ try{ Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/health | Out-Null; Start-Process 'http://127.0.0.1:8000'; break } catch { Start-Sleep -Seconds 1 } }"

".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

echo.
echo  De server is gestopt.
pause