@echo off
REM Trial import of a Falcon backup into a separate test copy of Pharmacy Manager.
REM Usage: double-click (uses the newest BACKUP_*.dmp or BACKUP_*.zip in this folder or the folder above it),
REM        or drag a backup file onto this file.
REM Your everyday data is not touched. Run it again any time with a newer backup.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe ( echo Run run.bat once first to set up the app. & pause & exit /b 1 )
set "DUMP=%~1"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d BACKUP_*.dmp BACKUP_*.zip 2^>nul') do set "DUMP=%~dp0%%f"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d "%~dp0..\BACKUP_*.dmp" "%~dp0..\BACKUP_*.zip" 2^>nul') do set "DUMP=%~dp0..\%%f"
if "%DUMP%"=="" ( echo No Falcon backup found. Put BACKUP_*.dmp in this folder or drag it onto this file. & pause & exit /b 1 )
echo Importing "%DUMP%" into the trial copy. This takes a few minutes...
cd backend
..\.venv\Scripts\python.exe -m app.falcon "%DUMP%" || ( pause & exit /b 1 )
start "" "%LOCALAPPDATA%\PharmacyManager\FalconTrial\falcon-trial-check.xlsx"
echo.
echo Done. The check sheet is opening in Excel. Double-click run_trial.bat to look around the trial copy.
pause
