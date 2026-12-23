@echo off
rem Double-click to start the app. The first start installs what it needs and takes a few minutes.
setlocal
cd /d "%~dp0"
title AI Data Analyst

if exist ".venv\ready.txt" goto run

echo First start: setting things up. This takes a few minutes and needs internet.
set "PY="
for %%V in (3.13 3.12 3.14 3.11 3.10) do (
  if not defined PY py -%%V -c "pass" >nul 2>&1 && set "PY=py -%%V"
)
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython

echo Using: %PY%
%PY% -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
echo ok> ".venv\ready.txt"

:run
if not exist ".env" copy ".env.example" ".env" >nul
echo.
echo The app opens in your browser at http://localhost:8501
echo Keep this window open. Close it to stop the app.
echo.
".venv\Scripts\python.exe" -m streamlit run app.py --server.address localhost
pause
exit /b

:nopython
echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and try again.
pause
exit /b 1

:failed
echo.
echo Setup failed. The error is in the lines above.
pause
exit /b 1
