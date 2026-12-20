@echo off
REM GO-LIVE: load Falcon's final backup into the everyday Pharmacy Manager database.
REM Use once, on switch-over day, after Falcon's last sale and a fresh Falcon backup.
REM Double-click (uses the newest BACKUP_*.dmp or BACKUP_*.zip in this folder or the folder above),
REM or drag the backup file onto this file.
REM A full copy of the current data is saved first. Practice data is cleared; user accounts are kept.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe ( echo Run run.bat once first to set up the app. & pause & exit /b 1 )
set "DUMP=%~1"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d BACKUP_*.dmp BACKUP_*.zip 2^>nul') do set "DUMP=%~dp0%%f"
if "%DUMP%"=="" for /f "delims=" %%f in ('dir /b /o:d "%~dp0..\BACKUP_*.dmp" "%~dp0..\BACKUP_*.zip" 2^>nul') do set "DUMP=%~dp0..\%%f"
if "%DUMP%"=="" ( echo No Falcon backup found. Put BACKUP_*.dmp in this folder or drag it onto this file. & pause & exit /b 1 )
echo ============================================================
echo  GO-LIVE: loading Falcon into your everyday Pharmacy Manager
echo ============================================================
cd backend
..\.venv\Scripts\python.exe -m app.falcon --go-live "%DUMP%" || ( pause & exit /b 1 )
start "" "%LOCALAPPDATA%\PharmacyManager\falcon-go-live-check.xlsx"
echo.
echo Done. The check sheet is opening in Excel. Start the app with run.bat (or the desktop shortcut).
pause
