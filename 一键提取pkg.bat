@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

REM ============================================================
REM  一键提取 Wallpaper Engine scene.pkg
REM  支持: 图片(.tex) / 视频(内嵌 mp4/webm) / 动图(多帧->GIF)
REM
REM  用法:
REM    1) 双击本 .bat —— 自动提取同目录下所有 .pkg
REM    2) 把 .pkg 文件 / 文件夹拖到本 .bat 上 —— 提取拖入的所有目标
REM ============================================================

cd /d "%~dp0"

echo ============================================
echo   检查 Python 环境
echo ============================================

set "PY=python"
python --version >nul 2>&1
if errorlevel 1 (
    py --version >nul 2>&1
    if errorlevel 1 (
        echo [错误] 未找到 Python，请先安装: https://www.python.org/downloads/
        timeout /t 10
        exit /b 1
    )
    set "PY=py"
)
%PY% --version

echo.
echo ============================================
echo   安装依赖 (lz4 / pillow / texture2ddecoder)
echo ============================================
%PY% -m pip install -q lz4 pillow texture2ddecoder

REM 验证依赖
%PY% -c "import lz4, PIL, texture2ddecoder" >nul 2>&1
if errorlevel 1 (
    echo [错误] 依赖安装或导入失败，请手动运行:
    echo        %PY% -m pip install lz4 pillow texture2ddecoder
    timeout /t 10
    exit /b 1
)
echo 依赖就绪。

echo.
echo ============================================
echo   提取 scene.pkg
echo   输出目录: extracted\^<pkg名^>\
echo     - 图片\     静态图片
echo     - 视频\     内嵌视频(mp4/webm)
echo     - 动图\     多帧动图(GIF + 帧序列)
echo ============================================

REM 收集目标：优先拖入参数；无参数则用同目录所有 pkg
set "TARGETS="
if not "%~1"=="" (
    :loop
    if "%~1"=="" goto run
    set "TARGETS=!TARGETS! "%~1""
    shift
    goto loop
)

:run
if "%TARGETS%"=="" (
    echo 未拖入文件，改为提取当前目录下所有 .pkg ...
    %PY% extract_pkg.py "*.pkg" --out extracted
) else (
    echo 目标: %TARGETS%
    %PY% extract_pkg.py %TARGETS% --out extracted
)

echo.
echo ============================================
echo   完成！文件已分类到 extracted 目录
echo ============================================
echo.
timeout /t 15
