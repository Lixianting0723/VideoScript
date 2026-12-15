@echo off
title Region Capture Viewer
cd /d "%~dp0"

echo ============================================
echo   Desktop Region Capture Viewer
echo ============================================
echo.
echo  Yellow frame on screen: drag edges/corners to resize, drag inside to move.
echo  Right window: live capture of the framed area.
echo  Press S in capture window to save PNG to outputs/captures/
echo  Close capture window to quit.
echo.

.venv\Scripts\pythonw.exe scripts\region_capture.py --fps 20

if errorlevel 1 (
    echo.
    echo [ERROR] Launch failed. Run debug mode to see the error:
    echo   .venv\Scripts\python.exe scripts\region_capture.py
    pause
)
