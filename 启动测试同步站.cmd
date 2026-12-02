@echo off
powershell.exe -NoProfile -File "%~dp0scripts\launch.ps1" -ProfileName peer-test %*
if errorlevel 1 pause
