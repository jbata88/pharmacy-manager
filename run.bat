@echo off
REM Pharmacy Manager - start on Windows. Needs Python 3.11+ (python.org, tick "Add to PATH").
REM The first run installs what is needed (this window shows progress). After that the app
REM runs in the background with no window and opens in your browser.
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo First run: setting up, this takes a minute...
  python -m venv .venv || goto :nopython
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\python -m pip install -r backend\requirements.txt || goto :error
)
REM After an update: install anything new in requirements.txt (e.g. the Excel reader for drug lists).
fc /b backend\requirements.txt .venv\requirements.installed >nul 2>&1 || (
  echo Updating components...
  .venv\Scripts\python -m pip install -r backend\requirements.txt || goto :error
  copy /y backend\requirements.txt .venv\requirements.installed >nul
)
if not exist .venv\shortcut.done call :shortcut
start "" ".venv\Scripts\pythonw.exe" "backend\launcher.py"
exit /b 0

:shortcut
REM Desktop shortcut that starts the app without any black window.
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Pharmacy Manager.lnk');" ^
  "$s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0backend\launcher.py\"';" ^
  "$s.WorkingDirectory='%~dp0'; $s.Description='Pharmacy Manager'; $s.Save()" >nul 2>&1
echo done> .venv\shortcut.done
exit /b 0

:nopython
echo Python was not found. Install Python 3.11 or newer from python.org and tick "Add python.exe to PATH".
pause
exit /b 1
:error
echo Setup failed. See the messages above.
pause
exit /b 1
