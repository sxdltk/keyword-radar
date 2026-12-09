#!/usr/bin/env bash
# 关键词雷达 Keyword Radar —— 本地服务器一键安装 / 升级 / 卸载
#
#   sudo bash deploy/install.sh              # 自动判断模式并安装
#   sudo bash deploy/install.sh --mode lite  # 强制轻量模式（512MB~1GB 机器推荐）
#   sudo bash deploy/install.sh --mode full  # 强制完整模式（2GB+ 推荐）
#   sudo bash deploy/install.sh --workers 6   # 自定义检索并发（12→6 可省约 60MB 峰值）
#   sudo bash deploy/install.sh --ocr-cli    # 完整模式也用 tesseract 子进程识别（快 10 倍）
#   sudo bash deploy/install.sh --no-ocr     # 不装 tesseract（省磁盘与瞬时内存）
#   sudo bash deploy/install.sh --no-auth    # 不启用访问口令（仅限纯内网）
#   sudo bash deploy/install.sh --upgrade    # 用当前目录代码覆盖并重启
#   sudo bash deploy/install.sh --uninstall  # 停服务并卸载（数据保留）
#
# 安装位置：/opt/keyword-radar    数据：/var/lib/keyword-radar    配置：/etc/keyword-radar/
set -euo pipefail

APP_SRC="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="${KR_APP_DIR:-/opt/keyword-radar}"
DATA_DIR="${KR_DATA_DIR:-/var/lib/keyword-radar}"
CONF_DIR="${KR_CONF_DIR:-/etc/keyword-radar}"
ENV_FILE="$CONF_DIR/keyword-radar.env"
UNIT="${KR_UNIT_FILE:-/etc/systemd/system/keyword-radar.service}"
SVC_USER="${KR_SVC_USER:-keywordradar}"
PORT="${KR_PORT:-8848}"
MODE=auto
WANT_OCR=1
WANT_AUTH=1
OCR_CLI=0
WORKERS=""
AUTH_USER=radar
AUTH_PASS=""
ACTION=install

BLUE="\033[1;34m"; GREEN="\033[1;32m"; YELLOW="\033[1;33m"; RED="\033[1;31m"; NC="\033[0m"
say()  { printf "%b\n" "$*"; }
ok()   { printf "%bOK  %b\n" "$GREEN" "$NC"; }
warn() { printf "%b!   %b\n" "$YELLOW" "$NC"; }
die()  { printf "%bFAIL %b\n" "$RED" "$NC"; printf "%b\n" "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="$2"; shift 2;;
    --port) PORT="$2"; shift 2;;
    --workers) WORKERS="$2"; shift 2;;
    --ocr-cli) OCR_CLI=1; shift;;
    --no-ocr) WANT_OCR=0; shift;;
    --no-auth) WANT_AUTH=0; shift;;
    --auth-user) AUTH_USER="$2"; shift 2;;
    --auth-pass) AUTH_PASS="$2"; shift 2;;
    --upgrade) ACTION=upgrade; shift;;
    --uninstall) ACTION=uninstall; shift;;
    -h|--help) sed -n '2,18p' "$0"; exit 0;;
    *) die "未知参数：$1（--help 看用法）";;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null 2>&1; then
    say "需要 root，正在用 sudo 重新执行…"
    exec sudo -E bash "$0" "$@"
  fi
  die "请用 sudo 运行"
fi

detect_mem_mb() {
  awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0
}
detect_lan_ip() {
  ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}' \
    || hostname -I 2>/dev/null | awk '{print $1}'
}

if [ "$MODE" = auto ]; then
  MEM_MB="$(detect_mem_mb)"
  if [ -n "$MEM_MB" ] && [ "$MEM_MB" -lt 900 ]; then
    MODE=lite
    say "检测到内存 $MEM_MB MB → 自动选择轻量模式（KR_LITE=1）"
  else
    MODE=full
    say "检测到内存 $MEM_MB MB → 选择完整模式"
  fi
fi

PKG=""
if command -v apt-get >/dev/null 2>&1; then PKG=apt
elif command -v dnf >/dev/null 2>&1; then PKG=dnf
elif command -v yum >/dev/null 2>&1; then PKG=yum
elif command -v apk >/dev/null 2>&1; then PKG=apk
fi
[ -n "$PKG" ] || die "未识别的包管理器，请手动安装依赖后用 --upgrade 重启服务"

have_systemd() { command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; }

if [ "$ACTION" = uninstall ]; then
  say "卸载中…"
  systemctl disable --now keyword-radar 2>/dev/null || true
  rm -f "$UNIT"
  systemctl daemon-reload || true
  if [ "$PKG" = apt ]; then apt-get remove -y tesseract-ocr tesseract-ocr-chi-sim >/dev/null 2>&1 || true; fi
  say "已卸载（程序与数据保留：$APP_DIR / $DATA_DIR）"
  exit 0
fi

say "1/6 安装系统依赖…"
if [ "$PKG" = apt ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq || warn "apt update 失败，跳过（依赖可能已就绪）"
  apt-get install -y -qq python3 python3-venv python3-pip >/dev/null || warn "python3 组件安装失败，使用现有版本"
  if [ "$WANT_OCR" = 1 ]; then
    apt-get install -y -qq tesseract-ocr tesseract-ocr-chi-sim >/dev/null 2>&1 || warn "tesseract 安装失败，截图 OCR 将不可用"
  fi
else
  $PKG install -y -q python3 python3-pip >/dev/null 2>&1 || $PKG install -y -q python3 >/dev/null 2>&1 || true
  if [ "$WANT_OCR" = 1 ]; then
    $PKG install -y -q tesseract tesseract-langpack-chi_sim >/dev/null 2>&1 || warn "tesseract 安装失败"
  fi
fi
ok "系统依赖就绪"

say "2/6 部署程序到 $APP_DIR …"
mkdir -p "$APP_DIR"
if [ "$ACTION" = upgrade ] && [ -d "$APP_DIR/app" ]; then
  cp -a "$APP_SRC/app" "$APP_DIR/" 2>/dev/null || true
  cp -a "$APP_SRC/web" "$APP_DIR/" 2>/dev/null || true
  cp -f "$APP_SRC"/run.py "$APP_DIR"/ 2>/dev/null || true
  cp -f "$APP_SRC"/requirements*.txt "$APP_DIR"/ 2>/dev/null || true
  ok "代码已覆盖（数据未动）"
else
  for item in app web tests run.py requirements.txt requirements-lite.txt README.md DEPLOY.md Dockerfile run.sh run.bat serve.sh; do
    [ -e "$APP_SRC/$item" ] && cp -a "$APP_SRC/$item" "$APP_DIR/"
  done
  chmod +x "$APP_DIR"/serve.sh "$APP_DIR"/run.sh 2>/dev/null || true
  ok "程序已部署"
fi

say "3/6 准备 Python 环境（模式：$MODE）…"
REQ=requirements.txt
[ "$MODE" = lite ] && REQ=requirements-lite.txt
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  if command -v uv >/dev/null 2>&1; then
    (cd "$APP_DIR" && uv venv .venv --python 3 >/dev/null 2>&1) || python3 -m venv "$APP_DIR/.venv"
  else
    python3 -m venv "$APP_DIR/.venv"
  fi
fi
PY="$APP_DIR/.venv/bin/python"
[ -x "$PY" ] || die "虚拟环境创建失败"

MIRRORS="https://pypi.tuna.tsinghua.edu.cn/simple https://mirrors.cloud.tencent.com/pypi/simple https://mirrors.huaweicloud.com/repository/pypi/simple https://mirrors.aliyun.com/pypi/simple"

ensure_pip() {
  "$PY" -m pip --version >/dev/null 2>&1 && return 0
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
  "$PY" -m pip --version >/dev/null 2>&1 && return 0
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py >/dev/null 2>&1 \
    && "$PY" /tmp/get-pip.py -q >/dev/null 2>&1 || true
  "$PY" -m pip --version >/dev/null 2>&1
}

install_reqs() {
  # 1) 首选 uv（快，且不依赖 venv 自带 pip）
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$PY" -r "$APP_DIR/$REQ" -q && return 0
  fi
  # 2) pip + 默认源
  ensure_pip || return 1
  "$PY" -m pip install -r "$APP_DIR/$REQ" -q && return 0
  # 3) 逐个镜像重试
  for idx in $MIRRORS; do
    warn "默认源失败，改用镜像 $idx"
    if command -v uv >/dev/null 2>&1; then
      uv pip install --python "$PY" -r "$APP_DIR/$REQ" -q -i "$idx" && return 0
    fi
    "$PY" -m pip install -r "$APP_DIR/$REQ" -q -i "$idx" && return 0
  done
  return 1
}
install_reqs || die "依赖安装失败"
if [ "$MODE" = lite ]; then
  "$PY" -m pip uninstall -y -q jieba Pillow lxml pytesseract >/dev/null 2>&1 || true
fi
ok "Python 依赖就绪（$REQ）"

say "4/6 配置运行用户与数据目录…"
if ! id -u "$SVC_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$SVC_USER" 2>/dev/null \
    || adduser -S -D -H -h "$DATA_DIR" -s /sbin/nologin "$SVC_USER" 2>/dev/null \
    || warn "创建服务用户失败，将以当前用户运行"
fi
mkdir -p "$DATA_DIR" "$CONF_DIR"
chown -R "$SVC_USER":"$SVC_USER" "$DATA_DIR" 2>/dev/null || true
chmod 750 "$DATA_DIR" 2>/dev/null || true
if [ "$SVC_USER" = root ]; then
  echo "KR_SVC_USER=root（测试用）" >&2
fi

if [ "$WANT_AUTH" = 1 ] && [ -z "$AUTH_PASS" ]; then
  AUTH_PASS="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)"
fi

say "5/6 写入配置 $ENV_FILE …"
mkdir -p "$CONF_DIR"
{
  echo "# 关键词雷达 Keyword Radar —— 由 deploy/install.sh 生成"
  echo "KR_DATA_DIR=$DATA_DIR"
  echo "KR_HOST=0.0.0.0"
  echo "KR_PORT=$PORT"
  if [ "$MODE" = lite ]; then echo "KR_LITE=1"; else echo "KR_LITE=0"; fi
  if [ -n "$WORKERS" ]; then
    echo "KR_MAX_WORKERS=$WORKERS"
  elif [ "$MODE" = lite ]; then
    echo "KR_MAX_WORKERS=4"
  else
    echo "KR_MAX_WORKERS=12"
  fi
  if [ "$OCR_CLI" = 1 ]; then echo "KR_OCR_CLI=1"; fi
  echo "KR_OCR_LANG=chi_sim+eng"
  echo "KR_RESULT_LIMIT=120"
  echo "PYTHONDONTWRITEBYTECODE=1"
  if [ "$WANT_OCR" = 0 ]; then echo "KR_DISABLE_OCR=1"; fi
  if [ "$WANT_AUTH" = 1 ]; then
    echo "KR_AUTH_USER=$AUTH_USER"
    echo "KR_AUTH_PASS=$AUTH_PASS"
  fi
} > "$ENV_FILE"
chmod 640 "$ENV_FILE"
chown root:"$SVC_USER" "$ENV_FILE" 2>/dev/null || true

say "6/6 配置 systemd 常驻服务…"
if have_systemd; then
  cat > "$UNIT" <<UNITEOF
[Unit]
Description=Keyword Radar (关键词雷达) 事件工作台
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SVC_USER
Group=$SVC_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/run.py
Restart=always
RestartSec=3
MemoryMax=400M
MemorySwapMax=200M
CPUWeight=50
TasksMax=96
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
UNITEOF
  systemctl daemon-reload
  systemctl enable keyword-radar >/dev/null 2>&1 || true
  systemctl restart keyword-radar
  sleep 3
  systemctl is-active --quiet keyword-radar && ok "服务已启动（systemctl status keyword-radar）" || warn "服务启动异常，请查 journalctl -u keyword-radar -n 50"
else
  warn "未检测到 systemd，改用内置守护脚本"
  # .kr-env 复用同一份配置（含访问口令），set -a 保证变量导出给 python 进程
  {
    echo "# 由 deploy/install.sh 生成，修改请编辑 $ENV_FILE"
    echo "set -a"
    echo ". $ENV_FILE"
    echo "set +a"
  } > "$APP_DIR/.kr-env"
  setsid --fork bash "$APP_DIR/serve.sh" >/dev/null 2>&1 || true
  sleep 2
  ok "已用 serve.sh 常驻"
fi

LAN_IP="$(detect_lan_ip)"
echo
say "=================================================="
ok "部署完成（模式：$MODE）"
say "=================================================="
say "局域网访问：http://$LAN_IP:$PORT/"
if [ "$WANT_AUTH" = 1 ]; then
  say "访问口令：用户 $AUTH_USER / 密码 $AUTH_PASS"
  say "（配置在 $ENV_FILE，改完执行 systemctl restart keyword-radar）"
fi
say ""
say "常用命令："
say "  systemctl status keyword-radar      # 看状态"
say "  journalctl -u keyword-radar -f      # 看实时日志"
say "  systemctl restart keyword-radar    # 重启"
say "  升级新代码：sudo bash deploy/install.sh --upgrade"
say ""
say "公网访问建议用 Cloudflare Tunnel（不开放任何入站端口）："
say "  sudo bash deploy/cloudflared/setup.sh"
say "详见 deploy/README.md 与 deploy/cloudflared/README.md"
