@echo off
setlocal
set "ROOT=%~dp0.."
if exist "%ROOT%\dist\okv-windows-x86_64.exe" (
  "%ROOT%\dist\okv-windows-x86_64.exe" %*
  exit /b %ERRORLEVEL%
)
if exist "%ROOT%\dist\okv.exe" (
  "%ROOT%\dist\okv.exe" %*
  exit /b %ERRORLEVEL%
)
python "%~dp0okv.py" %*
exit /b %ERRORLEVEL%
