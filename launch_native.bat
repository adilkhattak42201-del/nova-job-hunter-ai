@echo off
setlocal enableextensions
title NOVA Job Hunter AI

REM ==========================================================================
REM  NOVA Job Hunter AI - Native Desktop Launcher
REM  Launches the PySide6 QWebEngine desktop application wrapper silently.
REM ==========================================================================

set "PROJECT_DIR=%~dp0"
cd /d "%PROJECT_DIR%"

set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\pythonw.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\python.exe"
)

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python environment not found.
    exit /b 1
)

start "" "%PYTHON_EXE%" "%PROJECT_DIR%desktop_app.py"
endlocal
