@echo off
REM Pharmacy Manager - start on Windows. Needs Python 3.11+ (python.org, tick "Add to PATH").
cd /d "%~dp0"
if not exist .venv (
  echo First run: setting up, this takes a minute...
  python -m venv .venv || goto :nopython
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\python -m pip install -r backend\requirements.txt || goto :error
)
start "" http://127.0.0.1:8000
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
goto :eof
:nopython
echo Python was not found. Install Python 3.11 or newer from python.org and tick "Add python.exe to PATH".
pause
goto :eof
:error
echo Setup failed. See the messages above.
pause
