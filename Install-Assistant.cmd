@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PATH=%LOCALAPPDATA%\Programs\OpenAI\Codex\bin;%PATH%"
set "action=%~1"
set "loginFlag="
if /i "%~2"=="--no-codex" set "loginFlag=--no-codex"
if /i "%~2"=="--no-login" set "loginFlag=--no-login"
if not defined action set "action=menu"
:detect
if defined PYTHON (
    "%PYTHON%" scripts\runtime_check.py "%action%" || goto invalid
    set "runtime=%PYTHON%"
    goto run
)
for %%P in (".venv\Scripts\python.exe" "python.exe") do (
    "%%~P" scripts\runtime_check.py "%action%" >nul 2>&1
    if not errorlevel 1 (
        set "runtime=%%~P"
        goto run
    )
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
    if exist "%%~D\python.exe" (
        "%%~D\python.exe" scripts\runtime_check.py "%action%" >nul 2>&1
        if not errorlevel 1 (
            set "runtime=%%~D\python.exe"
            goto run
        )
    )
)
for %%V in (3 3.14 3.13 3.12 3.11) do (
    py -%%V scripts\runtime_check.py "%action%" >nul 2>&1
    if not errorlevel 1 (
        set "version=%%V"
        goto launcher
    )
)
if /i "%action%"=="diagnostics" goto missing
if /i "%action%"=="uninstall" goto missing
if defined triedPython goto missing
where winget.exe >nul 2>&1
if errorlevel 1 goto missing
choice /c YN /m "No compatible Python 3.11+ found. Install Python 3.13 for your Windows account using WinGet?"
if errorlevel 2 goto missing
set "triedPython=1"
winget.exe install --id Python.Python.3.13 --exact --source winget --scope user
if not errorlevel 1 goto detect
:missing
if exist wheelhouse echo Python must match the offline wheels.
echo Python 3.11 or newer is required. Install it with Tcl/Tk and pip, then try again.
echo https://www.python.org/downloads/windows/
:invalid
set "rc=1"
goto finish
:launcher
py -%version% "%CD%\scripts\install_assistant.py" "%action%" %loginFlag%
goto result
:run
"%runtime%" "%CD%\scripts\install_assistant.py" "%action%" %loginFlag%
:result
set "rc=%errorlevel%"
:finish
popd
if "%~1"=="" pause
exit /b %rc%
