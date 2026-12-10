@echo off
REM Stops Pharmacy Manager if it is running in the background.
REM (Normally use "Shut down" in the app's menu instead.)
set "PIDFILE=%LOCALAPPDATA%\PharmacyManager\pharmacy.pid"
if not exist "%PIDFILE%" ( echo Pharmacy Manager is not running. & timeout /t 3 >nul & exit /b 0 )
set /p PID=<"%PIDFILE%"
taskkill /pid %PID% /f >nul 2>&1 && echo Pharmacy Manager stopped. || echo Pharmacy Manager was not running.
del "%PIDFILE%" >nul 2>&1
timeout /t 3 >nul
