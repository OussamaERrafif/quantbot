@echo off
title QuantBot - Describe
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo.
echo ===== QuantBot System Description =====
echo.
quantbot terminal describe
echo.
pause
