@echo off
rem 关键词雷达 一键启动 (Windows)
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python，请先安装 Python 3.9+
  pause
  exit /b 1
)

where tesseract >nul 2>nul
if errorlevel 1 (
  echo [提示] 未检测到 tesseract，截图 OCR 将不可用。
  echo        安装地址: https://github.com/UB-Mannheim/tesseract/wiki
)

if not exist .venv (
  echo [1/2] 创建虚拟环境...
  python -m venv .venv
)
echo [2/2] 安装依赖...
call .venv\Scripts\activate
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo     默认源失败，改用阿里云镜像重试...
  python -m pip install -q -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r requirements.txt
)

echo 启动中 http://127.0.0.1:8848
python run.py
pause
