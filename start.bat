@echo off
title WiFi Mouse
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo Installation des dependances...
%PY% -m pip install -q --disable-pip-version-check aiohttp pynput mss pillow
echo.
%PY% server.py
echo.
echo Le serveur s est arrete.
pause
