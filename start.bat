@echo off
setlocal
cd /d "%~dp0"
call "%~dp0run_university.bat" start
if %ERRORLEVEL% NEQ 0 (
  echo.
  echo The University could not be started. The lines above say why.
  pause
  exit /b 1
)
exit /b 0
