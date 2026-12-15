@echo off
title HoKit Screen Viewer
cd /d "%~dp0"

echo ============================================
echo   HoKit Screen Viewer
echo ============================================
echo.
echo  Requirement: HoKit window open and in foreground.
echo  Default: capture HoKit window only, 20fps live display.
echo  Close the window to quit.
echo.

.venv\Scripts\pythonw.exe scripts\hokit_viewer.py --mode window --fps 20

if errorlevel 1 (
    echo.
    echo [ERROR] Launch failed. Run debug mode to see the error:
    echo   .venv\Scripts\python.exe scripts\hokit_viewer.py
    pause
)
