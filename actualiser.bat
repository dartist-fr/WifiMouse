@echo off
title WifiMouse - actualiser
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo Arret du serveur WifiMouse en cours...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object { $_.CommandLine -like '*server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 2 /nobreak >nul
echo Recherche de la derniere version sur GitHub...
%PY% server\server.py --update-now
if errorlevel 1 (
  echo.
  echo La mise a jour a echoue, rien n'a ete modifie.
  echo Relance du serveur avec la version actuelle...
) else (
  echo Relance du serveur...
)
start "" wscript.exe "%~dp0server\start_hidden.vbs"
echo.
echo Termine. Ouvre l'appli WifiMouse sur ton telephone pour verifier.
pause
