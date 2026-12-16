@echo off
setlocal
cd /d "%~dp0"
title BronChecker - installatie
echo.
echo  BronChecker installeren (eenmalig, duurt een paar minuten en haalt ongeveer 1,5 GB binnen)
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo  Python is niet gevonden. Installeer eerst Python 3.12:
  echo      winget install Python.Python.3.12
  echo  Sluit daarna dit venster en dubbelklik opnieuw op setup.bat.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo  [1/3] Virtuele omgeving maken...
  py -m venv .venv
  if errorlevel 1 goto :fout
) else (
  echo  [1/3] Virtuele omgeving bestaat al.
)

echo  [2/3] Pakketten installeren...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fout

echo  [3/3] AI-modellen downloaden...
".venv\Scripts\python.exe" -m scripts.download_models
if errorlevel 1 goto :fout

echo.
echo  Klaar. Dubbelklik nu op start.bat om BronChecker te starten.
echo.
pause
exit /b 0

:fout
echo.
echo  Er ging iets mis. Kopieer de foutmelding hierboven en stuur die door.
echo.
pause
exit /b 1