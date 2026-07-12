@echo off
title QuantBot - Universe
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo.
echo ===== QuantBot Universe: SPY QQQ IWM =====
echo.
quantbot terminal universe SPY QQQ IWM
echo.
pause
