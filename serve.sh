#!/usr/bin/env bash
# 关键词雷达 常驻启动脚本：崩溃自动重启。
#
# 配置方式（任选）：
#   1. 同目录放 .kr-env 文件（内容如：export KR_DATA_DIR=/data/workspace/keyword-radar-data）
#      登录口令单独放同级的 .kr-auth 文件（KR_AUTH_USER / KR_AUTH_PASS），两个实例共用
#   2. 启动前 export 环境变量，例如：
#        KR_DATA_DIR=/var/lib/kr KR_PORT=8848 KR_LITE=1 ./serve.sh
#
# 依赖解释器：默认用同目录 .venv/bin/python，找不到则回退到 PATH 里的 python3；
# 轻量模式可用 KR_PYTHON=.venv-lite/bin/python 指定。
set -u
APP="$(cd "$(dirname "$0")" && pwd)"

# 配置文件：.kr-env 是本实例的运行配置，.kr-auth 是登录口令（两个实例共用）。
# 想换文件用 KR_ENV_FILE / KR_AUTH_FILE 指定；口令文件不在仓库里，不进 Git。
for _cfg in "${KR_ENV_FILE:-$APP/.kr-env}" "${KR_AUTH_FILE:-$APP/.kr-auth}"; do
  if [ -f "$_cfg" ]; then
    # shellcheck disable=SC1091
    . "$_cfg"
  fi
done

DATA="${KR_DATA_DIR:-$APP/data}"
export KR_HOST="${KR_HOST:-0.0.0.0}"
export KR_PORT="${KR_PORT:-8848}"
export KR_DATA_DIR="$DATA"
mkdir -p "$DATA"
cd "$APP"

PY="${KR_PYTHON:-$APP/.venv/bin/python}"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3 || true)"
fi

echo "[serve] app=$APP data=$DATA python=$PY port=$KR_PORT lite=${KR_LITE:-0}" >> "$DATA/server.log"
while true; do
  echo "[serve] start $(date -Is)" >> "$DATA/server.log"
  "$PY" "$APP/run.py" >> "$DATA/server.log" 2>&1
  echo "[serve] exited rc=$?; restart in 3s" >> "$DATA/server.log"
  sleep 3
done