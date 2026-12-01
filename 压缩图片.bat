@echo off
chcp 65001 >nul
title tinypix 图片压缩
cd /d "%~dp0"

rem 若本机已装好带 Pillow 的 python，把这行删掉即可自动用 PATH 里的 python
set "PY=C:\Users\48609\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python"

if "%~1"=="" (
    "%PY%" "%~dp0tinypix.py" --gui
    goto :eof
)

rem 把图片或文件夹拖到本文件上即可，默认压到 源目录\compressed
"%PY%" "%~dp0tinypix.py" %*
echo.
echo 完成。按任意键关闭。
pause >nul
