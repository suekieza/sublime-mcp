@echo off
setlocal
pushd "%~dp0" || exit /b 1
echo Updating Text Assistant...
if not exist "assistant_ui\node_modules\.bin\tsc.cmd" goto prebuilt
where npm.cmd >nul 2>&1 || (
    for /d %%D in ("build\toolchain\node-*-win-x64") do if exist "%%D\npm.cmd" set "PATH=%%~fD;%PATH%"
)
where npm.cmd >nul 2>&1 || goto prebuilt
call npm.cmd --prefix assistant_ui run build || goto failed
goto update
:prebuilt
if not exist "build\assistant_ui\assistant.html" (
    echo Install Node.js and run npm ci in assistant_ui before building the desktop UI.
    goto failed
)
echo Using the existing desktop build. Run npm ci in assistant_ui to enable rebuilding.
:update
".venv\Scripts\python.exe" scripts\install_assistant.py update-text
set "result=%errorlevel%"
goto finish
:failed
set "result=1"
:finish
popd
pause
exit /b %result%
