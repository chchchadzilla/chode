@echo off
rem chode-start.bat — launch CHODE from this checkout (Windows).
setlocal
set "DIR=%~dp0"
rem `python` first: it is the active venv's interpreter when there is one (`py -3` would skip the venv).
rem The Microsoft Store stub fails here and falls through to the py launcher.
set "PY=python"
python --version >nul 2>nul || set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo CHODE needs Python 3.9+. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
%PY% "%DIR%chode-launcher.py" %*
