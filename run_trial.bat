@echo off
REM Opens Pharmacy Manager on the Falcon trial copy (made by import_falcon.bat) at http://127.0.0.1:8001
REM It runs next to the everyday app and does not touch its data. First sign-in: admin / admin.
cd /d "%~dp0"
if not exist "%LOCALAPPDATA%\PharmacyManager\FalconTrial\pharmacy.db" ( echo Run import_falcon.bat first. & pause & exit /b 1 )
set "PHARMACY_DATA_DIR=%LOCALAPPDATA%\PharmacyManager\FalconTrial"
set "PHARMACY_PORT=8001"
start "" ".venv\Scripts\pythonw.exe" "backend\launcher.py"
