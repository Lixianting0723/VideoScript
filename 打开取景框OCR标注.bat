@echo off
title Capture Viewer + OCR
cd /d "%~dp0"

echo ============================================
echo   Sample Frame + Output Window + OCR
echo ============================================
echo.
echo  Sample frame (yellow box on screen): drag edges/corners to resize, drag inside to move.
echo  Output window: live view + OCR feature boxes.
echo  Click on the output image -> auto-click the matching screen spot in sample frame.
echo  Scroll on output image -> scroll there (Shift = 2x faster).
echo  Press S in output window to save PNG to outputs/captures/
echo  Close output window to quit.
echo.

.venv\Scripts\pythonw.exe scripts\region_capture_ocr.py --fps 20 --ocr-interval 0.15

if errorlevel 1 (
    echo.
    echo [ERROR] Launch failed. Run debug mode to see the error:
    echo   .venv\Scripts\python.exe scripts\region_capture_ocr.py
    pause
)
