@echo off
title QuantBot - SPY
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo.
echo ===== QuantBot Run: SPY =====
echo.
quantbot terminal run SPY
echo.
pause
