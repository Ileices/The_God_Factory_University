@echo off
rem run_university.bat setup ^| start      used by the other scripts
setlocal
cd /d "%~dp0"
set "INSTALLED="
:again
call "%~dp0find_python.bat"
if not defined PY goto install
%PY% scripts\python_env.py %*
if %ERRORLEVEL% EQU 3 goto install
exit /b %ERRORLEVEL%

:install
if defined INSTALLED exit /b 3
set "INSTALLED=1"
call "%~dp0install_python.bat"
if %ERRORLEVEL% NEQ 0 exit /b 3
goto again
