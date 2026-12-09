#!/usr/bin/env bash
# 用部署密钥把本地仓库推到 GitHub（SSH 方式，凭据不出现在 URL / 命令行 / 日志里）
#
# 用法：
#   bash deploy/github-push.sh --check                     # 只验证 SSH 认证
#   bash deploy/github-push.sh --repo 账号/仓库            # 当前目录的仓库：设置 remote 并推送
#   bash deploy/github-push.sh --repo 账号/仓库 --dir /path # 指定目录
#   bash deploy/github-push.sh --repo 账号/仓库 --dry-run  # 只试推，不真的写
#
# 说明：部署密钥只对"你在 GitHub 上添加它的那个仓库"有效，
#       换仓库要在那个仓库再添加一次同一把公钥（Deploy keys 允许一把公钥加到多个仓库）。
set -u

ALIAS="github-kr"
KEY="${HOME}/.ssh/id_github"
REPO=""
DIR="."
DRY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check)   CHECK=1; shift ;;
    --repo)    REPO="$2"; shift 2 ;;
    --dir)     DIR="$2"; shift 2 ;;
    --alias)   ALIAS="$2"; shift 2 ;;
    --key)     KEY="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help)
      sed -n '2,14p' "$0"
      exit 0 ;;
    *)
      echo "未知参数：$1（用 --help 看用法）"
      exit 1 ;;
  esac
done

check_auth() {
  local out rc
  out="$(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -i "$KEY" "git@${ALIAS}" 2>&1)"
  rc=$?
  if echo "$out" | grep -q "successfully authenticated"; then
    echo "[check] SSH 认证通过：$(echo "$out" | head -1)"
    return 0
  fi
  echo "[check] SSH 认证失败：$(echo "$out" | head -2)"
  echo "[check] 多半是公钥还没加到仓库的 Deploy keys，或没勾 Allow write access"
  return 1
}

if [ "${CHECK:-0}" = "1" ]; then
  check_auth
  exit $?
fi

if [ ! -f "$KEY" ]; then
  echo "找不到私钥：$KEY，先跑 bash $(dirname "$0")/github-setup.sh"
  exit 1
fi

if ! check_auth; then
  exit 1
fi

if [ -z "$REPO" ]; then
  echo "缺少 --repo 账号/仓库"
  exit 1
fi

cd "$DIR" || { echo "目录不存在：$DIR"; exit 1; }
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "不是一个 git 仓库：$(pwd)"
  exit 1
fi

REMOTE="git@${ALIAS}:${REPO}.git"
echo "[push] 目标：$REMOTE（目录 $(pwd)）"
git remote set-url origin "$REMOTE"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
echo "[push] 当前分支：$BRANCH"
if [ "$DRY" = "1" ]; then
  git push --dry-run -u origin "$BRANCH"
  exit $?
fi
git push -u origin "$BRANCH"
rc=$?
if [ $rc -eq 0 ]; then
  echo "[push] 完成：https://github.com/$REPO"
fi
exit $rc
