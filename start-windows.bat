@echo off
rem ===================================================================
rem  k-means DJ launcher for DEVELOPMENT (runs the backend from this folder).
rem  For normal use, run install-windows.bat once and just open Mixxx.
rem  Double-click this file. It starts:
rem    1. the patched Mixxx
rem    2. the Python backend (creates .venv on first run)
rem    3. the web page http://127.0.0.1:8000
rem  Close this window (or press Ctrl+C) to stop the backend.
rem
rem  If your Mixxx source folder is not C:\mixxx, change MIXXX_DIR below.
rem  (Messages are in English on purpose: cmd.exe garbles UTF-8 text when
rem   Windows uses a non-UTF-8 code page such as 932 or 950.)
rem ===================================================================
setlocal

rem Make Python and pip read/write files as UTF-8 regardless of the
rem Windows code page (cp932 / cp950 would otherwise break things).
set "PYTHONUTF8=1"

rem Development mode: this window runs the backend from this folder, so
rem tell Mixxx not to start the installed copy (C:\mixxx\build\kmeans\kmeansdj).
set "MIXXX_KMEANSDJ_AUTOSTART=0"

set "MIXXX_DIR=C:\mixxx"
set "MIXXX_EXE=%MIXXX_DIR%\build\kmeans\mixxx.exe"

cd /d "%~dp0"

rem ---- Python virtual environment (first run only) --------------------
rem .venv\setup-ok is written only after pip succeeded, so a failed or
rem interrupted first run is retried automatically next time.
if exist ".venv\setup-ok" goto :have_venv
if exist ".venv\Scripts\python.exe" goto :install
echo [setup] First run: creating Python environment in .venv ...
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY goto :no_python
%PY% -m venv .venv
if errorlevel 1 goto :fail
:install
echo [setup] Installing Python packages ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo ok> ".venv\setup-ok"
:have_venv

rem ---- Mixxx -----------------------------------------------------------
tasklist /FI "IMAGENAME eq mixxx.exe" 2>nul | find /I "mixxx.exe" >nul
if not errorlevel 1 (
    echo [mixxx] Mixxx is already running.
) else if exist "%MIXXX_EXE%" (
    echo [mixxx] Starting %MIXXX_EXE%
    start "" /D "%MIXXX_DIR%" "%MIXXX_EXE%"
) else (
    echo [mixxx] Not found: %MIXXX_EXE%
    echo [mixxx] Edit MIXXX_DIR at the top of this file. Continuing without Mixxx.
)

rem ---- Open the web page a few seconds after the backend starts --------
start "" /MIN cmd /c "ping -n 6 127.0.0.1 >nul & start http://127.0.0.1:8000"

rem ---- Backend (runs in this window) -----------------------------------
echo [backend] Starting. Keep this window open while you play.
".venv\Scripts\python.exe" -m backend.server --auto-k
echo.
echo [backend] Stopped.
pause
exit /b 0

:no_python
echo [setup] Python was not found.
echo [setup] Install Python 3.10+ from https://www.python.org/downloads/
echo [setup] and tick "Add python.exe to PATH" in the installer.
pause
exit /b 1

:fail
echo [setup] Something went wrong. See the messages above.
pause
exit /b 1
