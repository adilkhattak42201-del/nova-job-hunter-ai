@echo off
setlocal enableextensions enabledelayedexpansion
title NOVA Job Hunter AI - Dashboard

REM ==========================================================================
REM  NOVA Job Hunter AI - Windows launcher
REM --------------------------------------------------------------------------
REM   * activates the project's Python virtual environment
REM   * verifies Streamlit is installed
REM   * starts the Streamlit dashboard
REM   * opens the dashboard in the default browser
REM   * reports startup errors clearly and stays open on failure
REM  Press Ctrl+C in this window (or close it) to stop NOVA gracefully.
REM ==========================================================================

set "PROJECT_DIR=%~dp0"
cd /d "%PROJECT_DIR%"

set "VENV_DIR=%PROJECT_DIR%.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "VENV_ACTIVATE=%VENV_DIR%\Scripts\activate.bat"
set "APP=%PROJECT_DIR%dashboard\app.py"
set "PORT=8501"

echo ============================================================
echo    NOVA Job Hunter AI  -  Dashboard Launcher
echo ============================================================
echo.

REM --- 1. Virtual environment present? ------------------------------
if not exist "%VENV_PY%" (
    echo [ERROR] Python virtual environment not found at:
    echo         %VENV_DIR%
    echo.
    echo         Create it once with:
    echo             py -3.11 -m venv .venv
    echo             .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    goto :fail
)

REM --- 2. Activate the virtual environment --------------------------
call "%VENV_ACTIVATE%"
if errorlevel 1 (
    echo [ERROR] Failed to activate the virtual environment.
    goto :fail
)

REM --- 3. Dashboard entry point present? ----------------------------
if not exist "%APP%" (
    echo [ERROR] Dashboard entry point not found:
    echo         %APP%
    goto :fail
)

REM --- 4. Streamlit installed? --------------------------------------
"%VENV_PY%" -c "import streamlit" 1>nul 2>&1
if errorlevel 1 (
    echo [ERROR] Streamlit is not installed in the virtual environment.
    echo         Install dependencies with:
    echo             .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    goto :fail
)

echo [OK] Environment ready.
echo [OK] Starting dashboard at http://localhost:%PORT%
echo      The browser will open automatically in a few seconds.
echo      Press Ctrl+C to stop NOVA.
echo.

REM --- 5. Open the browser shortly after the server boots -----------
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 4; Start-Process 'http://localhost:%PORT%/'"

REM --- 6. Run Streamlit in the foreground (graceful Ctrl+C shutdown)
"%VENV_PY%" -m streamlit run "%APP%" ^
    --server.port %PORT% ^
    --server.headless true ^
    --browser.gatherUsageStats false
set "EXIT_CODE=%errorlevel%"

echo.
if not "%EXIT_CODE%"=="0" (
    echo [WARN] Streamlit exited with code %EXIT_CODE%.
) else (
    echo NOVA dashboard stopped.
)
goto :done

:fail
echo.
echo Startup failed. Review the message above, then press any key to exit.
pause >nul
exit /b 1

:done
endlocal
