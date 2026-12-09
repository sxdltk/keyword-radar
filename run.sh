#!/usr/bin/env bash
# 关键词雷达 一键启动
set -e
cd "$(dirname "$0")"

PY=python3
command -v $PY >/dev/null 2>&1 || PY=python

if ! command -v tesseract >/dev/null 2>&1; then
  echo "[提示] 未检测到 tesseract，截图 OCR 将不可用。"
  echo "       Ubuntu/Debian: sudo apt install tesseract-ocr tesseract-ocr-chi-sim"
  echo "       macOS:         brew install tesseract tesseract-lang"
  echo "       Windows:       https://github.com/UB-Mannheim/tesseract/wiki"
fi

if [ ! -d .venv ]; then
  echo "[1/2] 创建虚拟环境…"
  $PY -m venv .venv
fi

echo "[2/2] 安装依赖…"
./.venv/bin/pip install -q --upgrade pip
if ! ./.venv/bin/pip install -q -r requirements.txt; then
  echo "    默认源失败，改用阿里云镜像重试…"
  ./.venv/bin/pip install -q -i https://mirrors.aliyun.com/pypi/simple/ \
    --trusted-host mirrors.aliyun.com -r requirements.txt
fi

echo "启动中 → http://127.0.0.1:${KR_PORT:-8848}"
exec ./.venv/bin/python run.py
