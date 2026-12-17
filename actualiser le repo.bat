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
echo Verification du raccourci de demarrage automatique...
powershell -NoProfile -Command "$startup = [Environment]::GetFolderPath('Startup'); $link = Join-Path $startup 'WiFiMouse.lnk'; $shell = New-Object -ComObject WScript.Shell; $shortcut = $shell.CreateShortcut($link); $shortcut.TargetPath = '%~dp0server\start_hidden.vbs'; $shortcut.WorkingDirectory = '%~dp0server'; $shortcut.Description = 'Demarre le serveur WifiMouse'; $shortcut.Save(); Write-Host ('Raccourci de demarrage : ' + $link)"
start "" wscript.exe "%~dp0server\start_hidden.vbs"
echo.
echo Termine. Ouvre l'appli WifiMouse sur ton telephone pour verifier.
pause
