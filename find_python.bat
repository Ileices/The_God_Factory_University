@echo off
rem Sets PY to any Python 3.8 or later. scripts\python_env.py, run with it, then finds the best one for the University.
set "PY="
for %%C in ("py -3" "python" "python3") do if not defined PY (
  %%~C -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && set "PY=%%~C"
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%LOCALAPPDATA%\Python\pythoncore-3*" "%ProgramFiles%\Python3*" "%SystemDrive%\Python3*" "%USERPROFILE%\miniconda3" "%USERPROFILE%\anaconda3") do if not defined PY if exist "%%~D\python.exe" (
  "%%~D\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && set PY="%%~D\python.exe"
)
exit /b 0
