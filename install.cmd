@echo off
rem install.cmd - the Windows (PowerShell / Command Prompt) form of ./install.sh: same options, same tool.
rem Windows does not run .sh files itself: typing ./install.sh opens it in a new window that closes at once,
rem so you never see the output. Use .\install.cmd here, or ./install.sh inside WSL (README "Windows").
setlocal
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo install.cmd: Python 3.8 or newer is required - install it from https://www.python.org/downloads/windows/ 1>&2
  if "%~1"=="" pause
  exit /b 1
)
if not exist "%~dp0tools\merakiplus.py" (
  echo install.cmd: run it from the git clone ^(tools\merakiplus.py is missing next to it^) 1>&2
  if "%~1"=="" pause
  exit /b 1
)
rem no options (or a double-click): guided mode - it finds the display and asks for everything (--help: all options)
set "CMD=install"
if "%~1"=="" set "CMD="
%PY% "%~dp0tools\merakiplus.py" %CMD% %*
exit /b %ERRORLEVEL%
