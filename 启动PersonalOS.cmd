@echo off
powershell.exe -NoProfile -File "%~dp0scripts\launch.ps1" -ProfileName local %*
if errorlevel 1 pause
