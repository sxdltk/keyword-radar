#!/usr/bin/env bash
# 安装 cloudflared 并接入关键词雷达
#
#   sudo bash deploy/cloudflared/setup.sh --token <TUNNEL_TOKEN>
#   sudo bash deploy/cloudflared/setup.sh --token <TUNNEL_TOKEN> --hostname radar.example.com
#
# 不带 --token 时只安装二进制，并打印控制台操作步骤。
set -euo pipefail

TOKEN=""
HOSTNAME_ARG=""
PORT=8848

while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="$2"; shift 2;;
    --hostname) HOSTNAME_ARG="$2"; shift 2;;
    --port) PORT="$2"; shift 2;;
    -h|--help) sed -n '2,6p' "$0"; exit 0;;
    *) echo "未知参数：$1" >&2; exit 1;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 && exec sudo -E bash "$0" "$@"
  echo "请用 sudo 运行" >&2; exit 1
fi

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) ASSET=cloudflared-linux-amd64;;
  aarch64|arm64) ASSET=cloudflared-linux-arm64;;
  *) echo "不支持的架构：$ARCH" >&2; exit 1;;
esac

if ! command -v cloudflared >/dev/null 2>&1; then
  echo "下载 cloudflared…"
  curl -fsSL -o /usr/local/bin/cloudflared "https://github.com/cloudflare/cloudflared/releases/latest/download/$ASSET"
  chmod +x /usr/local/bin/cloudflared
fi
cloudflared --version

if [ -z "$TOKEN" ]; then
  cat <<'EOF'

已安装 cloudflared。接下来两种接法，任选其一：

【A. Token 方式（最快，1 分钟）】
1) 打开 Cloudflare 控制台 → Zero Trust → Networks → Tunnels → Create tunnel
2) 名字随便填（如 keyword-radar），平台选 Debian/Ubuntu，复制那段 token
3) 在服务器执行：
     sudo bash deploy/cloudflared/setup.sh --token <把 token 贴这里>
4) 回到控制台 → 该隧道的 Public Hostnames → 添加一条：
     Subdomain: radar      Domain: 你的域名      Type: HTTP      URL: 127.0.0.1:8848
5) 访问 https://radar.你的域名  （第一次会让你输入 install.sh 打印的口令）

【B. 配置文件方式（可管理多条域名）】
1) 控制台创建隧道后，执行：
     cloudflared tunnel login
     cloudflared tunnel create keyword-radar
     cloudflared tunnel route dns keyword-radar radar.你的域名
2) 把凭据放到 /etc/cloudflared/，并参考 deploy/cloudflared/config.yml.example 写配置
3) systemctl enable --now cloudflared

【安全建议】
- 优先在 Zero Trust 里给这条 hostname 加一条 Access 策略（邮箱验证码 / SSO），
  比应用自身的口令体验更好；两者可以叠加使用。
- 隧道是出站连接，不需要在你的服务器开放任何入站端口。

EOF
  exit 0
fi

echo "注册隧道服务…"
if systemctl list-unit-files | grep -q '^cloudflared.service'; then
  systemctl stop cloudflared || true
fi
cloudflared service install "$TOKEN"
systemctl enable cloudflared >/dev/null 2>&1 || true
systemctl restart cloudflared
sleep 3
systemctl is-active --quiet cloudflared && echo "cloudflared 已运行" || echo "cloudflared 启动异常：journalctl -u cloudflared -n 50"

if [ -n "$HOSTNAME_ARG" ]; then
  echo
  echo "还差最后一步（在 Cloudflare 控制台操作）："
  echo "  Public Hostnames → 添加 → Subdomain: $HOSTNAME_ARG / Type: HTTP / URL: 127.0.0.1:$PORT"
fi
