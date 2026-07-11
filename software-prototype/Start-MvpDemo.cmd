@echo off
setlocal
set "ROOT=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\Start-MvpDemo.ps1" -OpenBrowser
echo.
echo Press any key to close this window.
pause >nul
