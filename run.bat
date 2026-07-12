@echo off
setlocal EnableExtensions
title QuantBot Launcher
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if not defined QB_PORT set "QB_PORT=8000"
if not "%~1"=="" set "DIRECT_MODE=1"
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"

if defined QB_PYTHON (
    set "PY=%QB_PYTHON%"
) else if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

"%PY%" -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python could not be started: %PY%
    echo         Install Python 3.11+, create .venv, or set QB_PYTHON to python.exe.
    goto fail
)

"%PY%" -c "import quantbot" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] The quantbot package is not installed in this Python environment.
    echo         Fix it with:  pip install -e .
    goto fail
)

rem Direct modes:
rem   run.bat web
rem   run.bat terminal SPY QQQ
rem   run.bat describe
rem   run.bat all
rem   run.bat spy
rem   run.bat universe SPY QQQ IWM
rem   run.bat trade SPY QQQ
if /i "%~1"=="web" goto web
if /i "%~1"=="describe" goto describe
if /i "%~1"=="all" goto full_report
if /i "%~1"=="spy" goto run_spy
if /i "%~1"=="terminal" (
    for /f "tokens=1,*" %%a in ("%*") do set "SYMS=%%b"
    goto terminal_run
)
if /i "%~1"=="live" (
    for /f "tokens=1,*" %%a in ("%*") do set "SYMS=%%b"
    goto terminal_run
)
if /i "%~1"=="universe" (
    for /f "tokens=1,*" %%a in ("%*") do set "SYMS=%%b"
    if not defined SYMS set "SYMS=SPY QQQ IWM"
    goto universe_run
)
if /i "%~1"=="trade" (
    for /f "tokens=1,*" %%a in ("%*") do set "SYMS=%%b"
    if not defined SYMS set "SYMS=SPY"
    goto trade_once
)

:menu
cls
echo ============================================
echo  QuantBot - choose an action
echo ============================================
echo.
echo  Reports
echo    1  Describe system
echo    2  Terminal describe
echo    3  Terminal run SPY
echo    4  Terminal run AAPL
echo    5  Terminal run custom symbol
echo    6  Terminal universe: SPY QQQ IWM
echo    7  Terminal custom universe
echo    8  Full report (describe + SPY + AAPL + universe)
echo.
echo  Live
echo    9  Web dashboard      http://127.0.0.1:%QB_PORT%
echo    10 Live terminal      Bloomberg-style TUI
echo.
echo  Trading
echo    11 Trade once: SPY
echo    12 Trade once: custom symbols
echo.
echo  q  Quit
echo.
set /p choice="Select [1-12/q]: "

if /i "%choice%"=="q" exit /b 0
if "%choice%"=="1" goto describe_json
if "%choice%"=="2" goto describe
if "%choice%"=="3" goto run_spy
if "%choice%"=="4" goto run_aapl
if "%choice%"=="5" goto custom_symbol
if "%choice%"=="6" (
    set "SYMS=SPY QQQ IWM"
    goto universe_run
)
if "%choice%"=="7" goto custom_universe
if "%choice%"=="8" goto full_report
if "%choice%"=="9" goto web
if "%choice%"=="10" goto terminal
if "%choice%"=="11" (
    set "SYMS=SPY"
    goto trade_once
)
if "%choice%"=="12" goto custom_trade

echo.
echo Unknown choice: %choice%
goto after_command

:describe_json
echo.
echo ===== QuantBot Describe =====
"%PY%" -m quantbot.main describe
goto after_command

:describe
echo.
echo ===== QuantBot Terminal Describe =====
"%PY%" -m quantbot.main terminal describe
goto after_command

:run_spy
echo.
echo ===== QuantBot Run: SPY =====
"%PY%" -m quantbot.main terminal run SPY
goto after_command

:run_aapl
echo.
echo ===== QuantBot Run: AAPL =====
"%PY%" -m quantbot.main terminal run AAPL
goto after_command

:custom_symbol
echo.
set "SYM="
set /p SYM=Symbol:
if not defined SYM goto menu
"%PY%" -m quantbot.main terminal run %SYM%
goto after_command

:custom_universe
echo.
set "SYMS="
set /p SYMS=Symbols (space-separated):
if not defined SYMS goto menu
goto universe_run

:universe_run
echo.
echo ===== QuantBot Universe: %SYMS% =====
"%PY%" -m quantbot.main terminal universe %SYMS%
goto after_command

:full_report
echo.
echo ============================================
echo  QuantBot Full System Report
echo ============================================
echo.
echo --- System Description ---
"%PY%" -m quantbot.main terminal describe
echo.
echo --- Running SPY ---
"%PY%" -m quantbot.main terminal run SPY
echo.
echo --- Running AAPL ---
"%PY%" -m quantbot.main terminal run AAPL
echo.
echo --- Cross-Sectional Universe: SPY QQQ IWM ---
"%PY%" -m quantbot.main terminal universe SPY QQQ IWM
echo.
echo ============================================
echo  All reports complete.
echo ============================================
goto after_command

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
goto after_command

:start_server
echo.
echo Starting QuantBot dashboard at http://127.0.0.1:%QB_PORT% ...
echo Press Ctrl+C to stop the server.
echo.
if not defined QB_NO_BROWSER start "" /b cmd /c "timeout /t 3 /nobreak >nul 2>nul & start http://127.0.0.1:%QB_PORT%/"
"%PY%" -m uvicorn quantbot.web:app --host 127.0.0.1 --port %QB_PORT%
goto after_command

:terminal
echo.
set "SYMS="
set /p SYMS=Watchlist symbols [Enter for SPY QQQ AAPL MSFT NVDA TSLA]:

:terminal_run
if not defined SYMS (
    "%PY%" -m quantbot.main terminal live
) else (
    "%PY%" -m quantbot.main terminal live %SYMS%
)
goto after_command

:custom_trade
echo.
set "SYMS="
set /p SYMS=Symbols to trade once [Enter for SPY]:
if not defined SYMS set "SYMS=SPY"

:trade_once
echo.
echo ===== QuantBot Trade Once: %SYMS% =====
"%PY%" -m quantbot.main trade %SYMS% --once
goto after_command

:after_command
if defined DIRECT_MODE exit /b 0
echo.
echo --------------------------------------------
echo  Done. Press any key to return to the menu.
echo --------------------------------------------
pause >nul
goto menu

:fail
echo.
pause
exit /b 1
