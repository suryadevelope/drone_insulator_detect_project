@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [.venv not found] Running setup.bat ...
    call "%~dp0setup.bat"
    if errorlevel 1 exit /b 1
)

".venv\Scripts\python.exe" -c "import serial, cv2, av, PySide6, usb.core, ultralytics" >nul 2>&1
if errorlevel 1 (
    echo [Missing dependencies] Installing requirements.txt into .venv ...
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 exit /b 1
)

echo === T12 Device Check ===
".venv\Scripts\python.exe" main.py --diag

echo.
echo === Launching Skydroid T12 YOLOv11 Viewer ===
".venv\Scripts\python.exe" main.py %*
if errorlevel 1 (
    echo [ERROR] Application exited with code %errorlevel%.
    exit /b %errorlevel%
)
exit /b 0
