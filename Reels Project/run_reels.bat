@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else (
    set "PY_EXE=python"
)

"%PY_EXE%" "scripts\edit_reels.py" %*
if errorlevel 1 (
    echo.
    echo [ERROR] Reels pipeline failed. Check the messages above.
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Export folder check karein: "%~dp0Export"
pause
