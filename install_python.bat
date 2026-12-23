@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo   The University needs Python 3.10 to 3.14 (64 bit).
echo   None that fits was found on this computer.
echo ============================================================
echo.
echo   Python 3.11 can be installed now, next to any other Python you have.
echo   It is about 25 MB to download, needs no administrator, and the
echo   other Pythons stay as they are.
echo.
set /p CONFIRM="Press Y to install it, or N to stop: "
if /i not "%CONFIRM%"=="Y" exit /b 1

set "INSTALLER=%TEMP%\python-3.11.9-amd64.exe"
set "URL=https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
echo Downloading from python.org ...
curl -fL -o "%INSTALLER%" "%URL%" 2>nul
if %ERRORLEVEL% NEQ 0 powershell -NoProfile -Command "[Net.ServicePointManager]::SecurityProtocol = 'Tls12'; Invoke-WebRequest -UseBasicParsing -Uri '%URL%' -OutFile '%INSTALLER%'"
powershell -NoProfile -Command "$s = Get-AuthenticodeSignature '%INSTALLER%'; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'Python Software Foundation') { exit 1 }"
if %ERRORLEVEL% NEQ 0 (
  echo The download failed, or the file is not signed by the Python Software Foundation. It was not started.
  echo You can get Python 3.11 or 3.12 yourself: https://www.python.org/downloads/
  exit /b 1
)
echo Installing ...
rem PrependPath=0: programs that rely on the Python that is first on the PATH now are not disturbed
"%INSTALLER%" /passive InstallAllUsers=0 PrependPath=0 Include_test=0 Include_launcher=1 InstallLauncherAllUsers=0
if %ERRORLEVEL% NEQ 0 (
  echo The installer stopped with code %ERRORLEVEL%.
  exit /b 1
)
exit /b 0
