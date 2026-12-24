@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PATH=%LOCALAPPDATA%\Programs\OpenAI\Codex\bin;%PATH%"
set "action=%~1"
set "loginFlag="
if /i "%~2"=="--no-login" set "loginFlag=--no-login"
if not defined action set "action=menu"
:detect
set "runtime=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if exist "%runtime%" goto run
set "runtime=%ProgramFiles%\Python313\python.exe"
if exist "%runtime%" goto run
py -3.13 -V >nul 2>&1
if not errorlevel 1 goto launcher
set "runtime=%CD%\.venv\Scripts\python.exe"
"%runtime%" -V >nul 2>&1
if not errorlevel 1 goto run
python.exe -c "import sys;sys.exit(sys.version_info[:2]!=(3,13))" >nul 2>&1
if not errorlevel 1 goto pathpython
if /i "%action%"=="diagnostics" goto missing
if /i "%action%"=="uninstall" goto missing
if defined triedPython goto missing
where winget.exe >nul 2>&1
if errorlevel 1 goto missing
choice /c YN /m "Python 3.13 is missing. Install it for your Windows account using WinGet?"
if errorlevel 2 goto missing
set "triedPython=1"
winget.exe install --id Python.Python.3.13 --exact --source winget --scope user
if not errorlevel 1 goto detect
:missing
echo Python 3.13 is required. Install it with Tcl/Tk and pip, then try again.
echo https://www.python.org/downloads/windows/
set "rc=1"
goto finish
:launcher
py -3.13 "%CD%\scripts\install_assistant.py" "%action%" %loginFlag%
goto result
:pathpython
python.exe "%CD%\scripts\install_assistant.py" "%action%" %loginFlag%
goto result
:run
"%runtime%" "%CD%\scripts\install_assistant.py" "%action%" %loginFlag%
:result
set "rc=%errorlevel%"
:finish
popd
if "%~1"=="" pause
exit /b %rc%
