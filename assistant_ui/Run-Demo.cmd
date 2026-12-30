@echo off
setlocal
cd /d "%~dp0.."
if not exist "build\assistant_ui\demo.html" (
    echo Run npm ci and npm run build in assistant_ui first.
    pause
    exit /b 1
)
if exist ".venv\Lib\site-packages\webview" (
    start "" ".venv\Scripts\pythonw.exe" "assistant_ui\host\demo.py"
) else (
    start "" "build\assistant_ui\demo.html"
)
