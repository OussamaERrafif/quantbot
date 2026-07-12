@echo off
title QuantBot Web Dashboard
cd /d "%~dp0"
echo ============================================
echo  QuantBot Web Dashboard
echo ============================================
echo.
echo  Starting server at http://127.0.0.1:8000
echo  Press Ctrl+C to stop
echo.
python -m uvicorn quantbot.web:app --host 127.0.0.1 --port 8000 --reload
pause
