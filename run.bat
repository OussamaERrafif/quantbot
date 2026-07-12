@echo off
title QuantBot
cd /d "%~dp0"

call .venv\Scripts\activate.bat

echo =============================================
echo  QuantBot - Quantitative Trading System
echo =============================================
echo.
echo Available commands:
echo   1. Describe system
echo   2. Run SPY (single symbol)
echo   3. Run AAPL (single symbol)
echo   4. Run universe: SPY, QQQ, IWM
echo   5. Terminal describe (rich output)
echo   6. Terminal run SPY (rich output)
echo   7. Terminal run universe (rich output)
echo   8. Run custom symbol
echo   9. Run custom universe
echo   q. Quit
echo.

:menu
set /p choice="Select [1-9/q]: "

if "%choice%"=="1" quantbot describe
if "%choice%"=="2" quantbot run SPY
if "%choice%"=="3" quantbot run AAPL
if "%choice%"=="4" quantbot universe SPY QQQ IWM
if "%choice%"=="5" quantbot terminal describe
if "%choice%"=="6" quantbot terminal run SPY
if "%choice%"=="7" quantbot terminal universe SPY QQQ IWM
if "%choice%"=="8" (
    set /p sym="Symbol: "
    quantbot terminal run %sym%
)
if "%choice%"=="9" (
    set /p syms="Symbols (space-separated): "
    quantbot terminal universe %syms%
)
if "%choice%"=="q" exit /b

echo.
echo --------------------------------------------
echo  Done. Press any key to return to menu...
echo --------------------------------------------
pause >nul
goto menu
