@echo off
chcp 65001 >nul
title 安装运行环境
cd /d "%~dp0"

echo ============================================
echo   安装运行环境（自动创建 .venv）
echo ============================================
echo.

REM ---- 1. 找 Python ----
where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没找到 Python，请先安装 Python 3.14：
    echo   https://www.python.org/downloads/
    echo 安装时务必勾选 "Add Python to PATH"。
    pause
    exit /b 1
)
python --version

REM ---- 2. 建虚拟环境 ----
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [1/3] 创建虚拟环境 .venv ...
    python -m venv .venv
    if errorlevel 1 ( echo [错误] 创建失败 & pause & exit /b 1 )
) else (
    echo [1/3] .venv 已存在，跳过创建。
)

REM ---- 3. 升级 pip ----
echo.
echo [2/3] 升级 pip ...
.venv\Scripts\python.exe -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple

REM ---- 4. 装 torch CPU 版（小，避免拉几百MB的CUDA包）----
echo.
echo [3/4] 安装 torch CPU 版（约200MB，请耐心）...
.venv\Scripts\python.exe -m pip install torch==2.15.0+cpu torchvision==0.29.2+cpu --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
    echo [提示] CPU 源装失败，改用默认源（可能较大）...
    .venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
)

REM ---- 5. 装其余依赖 ----
echo.
echo [4/4] 安装其余依赖 ...
.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 ( echo [错误] 依赖安装失败 & pause & exit /b 1 )

echo.
echo ============================================
echo   安装完成！现在双击「打开取景框OCR标注.bat」即可运行
echo ============================================
pause
