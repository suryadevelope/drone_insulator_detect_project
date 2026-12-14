@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo === [1/5] Checking Python ===
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not on PATH. Install Python 3.10+ and re-run setup.bat.
    exit /b 1
)
python --version

echo.
echo === [2/5] Creating / verifying .venv ===
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv.
        exit /b 1
    )
) else (
    echo .venv already exists.
)

echo.
echo === [3/5] Installing dependencies into .venv ===
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [ERROR] pip upgrade failed.
    exit /b 1
)
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install requirements.txt.
    exit /b 1
)

echo.
echo === [4/5] Verifying imports, YOLOv11 model, and unit tests ===
".venv\Scripts\python.exe" -c "import serial, numpy, cv2, av, PySide6, usb.core, ultralytics, torch; print('All core packages OK (ultralytics', ultralytics.__version__, ', torch', torch.__version__, ')')"
if errorlevel 1 (
    echo [ERROR] Package import check failed.
    exit /b 1
)

".venv\Scripts\python.exe" -c "from t12_windows_ai.ai.insulator_detector import InsulatorDetector; d = InsulatorDetector(); ok = d.load(); print('AI model ready:', ok, d.active_model_name)"
if errorlevel 1 (
    echo [ERROR] YOLOv11 model check failed.
    exit /b 1
)

".venv\Scripts\python.exe" -m unittest discover -s tests -v
if errorlevel 1 (
    echo [ERROR] Unit tests failed.
    exit /b 1
)

echo.
echo === [5/5] Checking T12 USB / COM device ===
".venv\Scripts\python.exe" main.py --diag

echo.
echo [OK] Setup complete. Run run.bat to start the T12 YOLOv11 viewer.
exit /b 0
