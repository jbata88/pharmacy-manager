@echo off
REM Stops the Falcon trial copy started by run_trial.bat.
set "PIDFILE=%LOCALAPPDATA%\PharmacyManager\FalconTrial\pharmacy.pid"
if not exist "%PIDFILE%" ( echo The trial copy is not running. & timeout /t 3 >nul & exit /b 0 )
set /p PID=<"%PIDFILE%"
taskkill /pid %PID% /f >nul 2>&1 && echo Trial copy stopped. || echo The trial copy was not running.
del "%PIDFILE%" >nul 2>&1
timeout /t 3 >nul
