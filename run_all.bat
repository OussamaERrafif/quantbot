@echo off
title QuantBot - Full Report
cd /d "%~dp0"
call .venv\Scripts\activate.bat

echo ============================================
echo  QuantBot Full System Report
echo ============================================
echo.
echo --- System Description ---
quantbot terminal describe
echo.

echo --- Running SPY ---
quantbot terminal run SPY
echo.

echo --- Running AAPL ---
quantbot terminal run AAPL
echo.

echo --- Cross-Sectional Universe: SPY QQQ IWM ---
quantbot terminal universe SPY QQQ IWM
echo.

echo ============================================
echo  All reports complete.
echo ============================================
pause
