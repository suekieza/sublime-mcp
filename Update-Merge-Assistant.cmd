@echo off
setlocal
pushd "%~dp0" || exit /b 1
".venv\Scripts\python.exe" scripts\install_assistant.py update-merge
set "result=%errorlevel%"
popd
pause
exit /b %result%
