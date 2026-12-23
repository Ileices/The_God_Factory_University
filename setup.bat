@echo off
setlocal
cd /d "%~dp0"
call "%~dp0run_university.bat" setup
if %ERRORLEVEL% NEQ 0 (
  echo.
  echo The University could not be set up. The lines above say why.
  pause
  exit /b 1
)
echo.
echo Double-click start.bat to open the University.
pause
exit /b 0
