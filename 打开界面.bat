@echo off
chcp 65001 >nul
title tinypix 图片压缩
cd /d "%~dp0"

rem 若本机已装好带 Pillow 的 python，把这行删掉即可自动用 PATH 里的 pythonw
set "PYW=C:\Users\48609\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw"

where python >nul 2>&1
if errorlevel 1 (
    echo 需要 Python 3.9+，并安装 Pillow： python -m pip install pillow
    pause
    exit /b 1
)

start "" "%PYW%" "%~dp0tinypix.py" --gui
