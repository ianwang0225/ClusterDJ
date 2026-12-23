@echo off
rem ===================================================================
rem  k-means DJ plugin installer for Windows
rem
rem  Double-click this file. It will:
rem    1. apply mixxx-patch\kmeans-dj-bridge.patch to C:\mixxx
rem    2. rebuild Mixxx (only changed files)
rem    3. install the backend + its own Python environment next to
rem       mixxx.exe  (C:\mixxx\build\kmeans\kmeansdj)
rem    4. move old analysis caches to %LOCALAPPDATA%\Mixxx\kmeansdj
rem  After that, Mixxx starts the backend by itself and this folder can
rem  be deleted.
rem
rem  Mixxx source somewhere else?  install-windows.bat --mixxx D:\src\mixxx
rem  (Messages from this .bat are English because cmd.exe garbles UTF-8;
rem   the installer itself prints Chinese through Python.)
rem ===================================================================
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto :no_python

%PY% "%~dp0tools\install.py" %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%

:no_python
echo Python was not found.
echo Install Python 3.10+ from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer.
pause
exit /b 1
