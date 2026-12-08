@echo off
title Configuration HTTPS WiFiMouse
cd /d "%~dp0"
net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Cette configuration doit etre lancee en administrateur.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_https.ps1"
echo.
pause
