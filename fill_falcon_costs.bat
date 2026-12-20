@echo off
REM Fills in the cost price of Falcon items that came in without one, and each item's tax % (from the Falcon backup).
REM Only empty costs are filled; tax % is set from Falcon except where you changed it yourself. A copy of the data is saved first. Safe to run again.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe ( echo Run run.bat once first to set up the app. & pause & exit /b 1 )
set "DUMP=%~1"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d BACKUP_*.dmp BACKUP_*.zip 2^>nul') do set "DUMP=%~dp0%%f"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d "%~dp0..\BACKUP_*.dmp" "%~dp0..\BACKUP_*.zip" 2^>nul') do set "DUMP=%~dp0..\%%f"
if "%DUMP%"=="" ( echo No Falcon backup found. Put BACKUP_*.dmp in this folder or drag it onto this file. & pause & exit /b 1 )
cd backend
..\.venv\Scripts\python.exe -m app.falcon --fill-costs "%DUMP%"
echo.
echo Done. Refresh the app page (F5) to see the costs and tax rates.
pause
