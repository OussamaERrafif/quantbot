@echo off
setlocal EnableExtensions
title QuantBot Live
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not defined QB_PORT set "QB_PORT=8000"

rem ---------- sanity checks ----------
python -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found on PATH ^(or is the Microsoft Store stub^).
    echo         Install Python 3.11+ and try again.
    goto fail
)
python -c "import quantbot" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] The quantbot package is not installed in this Python environment.
    echo         Fix it with:  pip install -e .
    goto fail
)

rem ---------- direct modes: run_live.bat web | run_live.bat terminal [SYMBOLS...] ----------
if /i "%~1"=="web" goto web
if /i "%~1"=="terminal" (
    for /f "tokens=1,*" %%a in ("%*") do set "SYMS=%%b"
    goto terminal_run
)

:menu
echo.
echo ============================================
echo  QuantBot Live - choose your front-end
echo ============================================
echo.
echo  [1] Web dashboard  - browser at http://127.0.0.1:%QB_PORT%
echo  [2] Live terminal  - Bloomberg-style, in this window
echo  [3] Quit
echo.
choice /c 123 /n /m "Pick [1-3]: "
if errorlevel 3 exit /b 0
if errorlevel 2 goto terminal
if errorlevel 1 goto web
goto menu

rem ---------- web dashboard ----------
:web
set "BUSY_PID="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%QB_PORT% .*LISTENING"') do set "BUSY_PID=%%p"
if not defined BUSY_PID goto start_server
echo.
echo Port %QB_PORT% is already in use ^(PID %BUSY_PID%^) - probably an old QuantBot server.
echo.
choice /c ORQ /n /m "[O]pen browser to the running server, [R]estart it fresh, [Q]uit: "
if errorlevel 3 exit /b 0
if errorlevel 2 (
    taskkill /pid %BUSY_PID% /f >nul 2>nul
    timeout /t 1 /nobreak >nul 2>nul
    goto start_server
)
if not defined QB_NO_BROWSER start "" "http://127.0.0.1:%QB_PORT%/"
goto end

:start_server
echo.
echo Starting QuantBot dashboard at http://127.0.0.1:%QB_PORT% ...
echo Press Ctrl+C to stop the server.
echo.
rem open the browser only after the server has had time to bind
if not defined QB_NO_BROWSER start "" /b cmd /c "timeout /t 3 /nobreak >nul 2>nul & start http://127.0.0.1:%QB_PORT%/"
python -m uvicorn quantbot.web:app --host 127.0.0.1 --port %QB_PORT%
goto end

rem ---------- live terminal ----------
:terminal
echo.
set "SYMS="
set /p SYMS=Watchlist symbols [Enter for SPY QQQ AAPL MSFT NVDA TSLA]:

:terminal_run
if not defined SYMS (
    python -m quantbot.main terminal live
) else (
    python -m quantbot.main terminal live %SYMS%
)
goto end

:fail
echo.
pause
exit /b 1

:end
echo.
pause
exit /b 0
