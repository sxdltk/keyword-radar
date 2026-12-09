#!/usr/bin/env bash
# 在本机准备 GitHub SSH 接入（部署密钥 / deploy key 方式）
#
#   1. 生成 ed25519 密钥对：私钥只留在这台机器（600 权限），不会出现在任何 URL、命令行或日志里
#   2. 写 ~/.ssh/config 别名（默认 github-kr），推送时用 git@github-kr:账号/仓库.git
#   3. 把 github.com 写进 known_hosts，免掉交互式确认
#   4. 打印公钥 —— 需要你手动贴到 GitHub：仓库 -> Settings -> Deploy keys -> Add deploy key
#      要推送权限就勾上 "Allow write access"
#
# 用法：
#   bash deploy/github-setup.sh                 # 默认 ~/.ssh/id_github + 别名 github-kr
#   bash deploy/github-setup.sh --alias gh-kr   # 换别名
#   bash deploy/github-setup.sh --key ~/.ssh/kr_ed25519
set -u

KEY="${HOME}/.ssh/id_github"
ALIAS="github-kr"

while [ $# -gt 0 ]; do
  case "$1" in
    --key)   KEY="$2"; shift 2 ;;
    --alias) ALIAS="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,16p' "$0"
      exit 0 ;;
    *)
      echo "未知参数：$1（用 --help 看用法）"
      exit 1 ;;
  esac
done

mkdir -p "${HOME}/.ssh"
chmod 700 "${HOME}/.ssh"

if [ ! -f "$KEY" ]; then
  echo "[setup] 生成密钥对：$KEY"
  ssh-keygen -t ed25519 -C "keyword-radar@$(hostname)" -f "$KEY" -N "" >/dev/null
  echo "[setup] 私钥只保存在本机，不会被读取或外传"
else
  echo "[setup] 密钥已存在，保留不覆盖：$KEY"
fi
chmod 600 "$KEY"
chmod 644 "${KEY}.pub"

touch "${HOME}/.ssh/config"
chmod 600 "${HOME}/.ssh/config"
if grep -q "^Host ${ALIAS}$" "${HOME}/.ssh/config"; then
  echo "[setup] ssh config 已有别名：${ALIAS}（跳过）"
else
  cat >> "${HOME}/.ssh/config" <<EOF

Host ${ALIAS}
  HostName github.com
  User git
  IdentityFile ${KEY}
  IdentitiesOnly yes
EOF
  echo "[setup] 已写入 ssh config 别名：${ALIAS}"
fi

if [ ! -s "${HOME}/.ssh/known_hosts" ] || ! grep -q "github.com" "${HOME}/.ssh/known_hosts"; then
  ssh-keyscan -t rsa,ecdsa,ed25519 github.com >> "${HOME}/.ssh/known_hosts" 2>/dev/null
  echo "[setup] 已把 github.com 写进 known_hosts"
fi
chmod 600 "${HOME}/.ssh/known_hosts" 2>/dev/null || true

echo
echo "================ 需要你手动完成一步 ================"
echo "1) 打开要推送的仓库 -> Settings -> Deploy keys -> Add deploy key"
echo "2) Title 随便填（比如 keyword-radar），Key 粘贴下面这一整行："
echo
cat "${KEY}.pub"
echo
echo "3) 要能推送就勾上 \"Allow write access\""
echo "==================================================="
echo
echo "贴完后自检： bash $(dirname "$0")/github-push.sh --check"
