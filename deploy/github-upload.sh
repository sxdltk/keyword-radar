#!/usr/bin/env bash
# 把这台机器上写好的代码提交并推送到 GitHub（SSH 部署密钥方式）
#
# 用法：
#   bash deploy/github-upload.sh --repo 你的账号/你的仓库
#   bash deploy/github-upload.sh --repo 你的账号/你的仓库 --message "说明这次改了什么"
#   bash deploy/github-upload.sh --repo 你的账号/你的仓库 --dry-run      # 只看会带哪些文件
#   bash deploy/github-upload.sh --repo 你的账号/你的仓库 --no-push      # 只提交不推
#
# 排除项（写进 .gitignore）：虚拟环境、缓存、运行数据、截图、日志、密钥文件
set -u

ALIAS="github-kr"
REPO=""
DIR=""
MSG=""
BRANCH=""
DRY=0
NOPUSH=0
FORCE=0
REMOTE_URL=""

while [ $# -gt 0 ]; do
  case "$1" in
    --repo)        REPO="$2"; shift 2 ;;
    --dir)         DIR="$2"; shift 2 ;;
    --message)     MSG="$2"; shift 2 ;;
    --branch)      BRANCH="$2"; shift 2 ;;
    --remote-url)  REMOTE_URL="$2"; shift 2 ;;
    --alias)       ALIAS="$2"; shift 2 ;;
    --dry-run)     DRY=1; shift ;;
    --no-push)     NOPUSH=1; shift ;;
    --force-remote) FORCE=1; shift ;;
    -h|--help)
      sed -n '2,14p' "$0"
      exit 0 ;;
    *)
      echo "未知参数：$1（用 --help 看用法）"
      exit 1 ;;
  esac
done

SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
DIR="${DIR:-$(dirname "$SELF_DIR")}"
cd "$DIR" || { echo "目录不存在：$DIR"; exit 1; }

if [ -z "$REPO" ] && [ -z "$REMOTE_URL" ]; then
  echo "缺少 --repo 账号/仓库"
  exit 1
fi

if [ ! -f "${HOME}/.ssh/id_github" ]; then
  echo "没有部署密钥，先跑 bash $(dirname "$0")/github-setup.sh"
  exit 1
fi

GITIGNORE="${GITIGNORE:-}"
if [ -z "$GITIGNORE" ]; then
  GITIGNORE="$(mktemp)"
  cat > "$GITIGNORE" <<'EOF'
# 运行数据与上传的截图：绝不入库
data/
*.sqlite3
*.sqlite3-wal
*.sqlite3-shm
# 虚拟环境
.venv/
.venv-lite/
venv/
# 缓存
__pycache__/
*.pyc
.pytest_cache/
# 运行日志与本机配置
*.log
.kr-env
.env
.env.*
# 凭据
*.pem
*_rsa
id_rsa*
id_ed25519*
*.pub
# 本机私有部署凭据
DEPLOY.local.md
# 截图与产物
docs/
tests/.ui-batch-data/
tests/fixtures/batch/
tests/fixtures/batch10/
EOF
fi

if [ ! -d ".git" ]; then
  echo "[upload] 这还不是 git 仓库，正在 git init"
  git init -q
fi

if ! git config user.name >/dev/null 2>&1; then
  git config user.name "keyword-radar"
  echo "[upload] 已设置 git user.name=keyword-radar"
fi
if ! git config user.email >/dev/null 2>&1; then
  git config user.email "keyword-radar@localhost"
  echo "[upload] 已设置 git user.email=keyword-radar@localhost"
fi

if [ ! -f ".gitignore" ]; then
  cp "$GITIGNORE" .gitignore
  echo "[upload] 已写入 .gitignore（排除虚拟环境、运行数据、截图、日志、密钥）"
fi

BRANCH="${BRANCH:-$(git symbolic-ref --short HEAD 2>/dev/null || true)}"
case "$BRANCH" in
  ""|HEAD) BRANCH="main" ;;
esac
git branch -M "$BRANCH" >/dev/null 2>&1 || true

git add -A 2>/dev/null
PENDING="$(git status --porcelain | wc -l | tr -d ' ')"
SIZE="$(git diff --cached --numstat 2>/dev/null | wc -l | tr -d ' ')"
echo "[upload] 目录：$(pwd)"
echo "[upload] 待提交条目：${PENDING}   分支：${BRANCH}"

if [ "$DRY" = "1" ]; then
  echo "[upload] --dry-run：以下是最多 40 条待提交内容"
  git status --porcelain | head -40
  echo "[upload] 已忽略的关键目录："
  git check-ignore -v data .venv .venv-lite 2>/dev/null | head -5 || true
  exit 0
fi

if [ "$PENDING" != "0" ]; then
  MSG="${MSG:-更新 $(date '+%Y-%m-%d %H:%M')}"
  git commit -q -m "$MSG"
  echo "[upload] 已提交：$MSG"
else
  echo "[upload] 没有新改动，跳过提交"
fi

if [ "$NOPUSH" = "1" ]; then
  echo "[upload] --no-push：到此为止"
  exit 0
fi

URL="${REMOTE_URL:-git@${ALIAS}:${REPO}.git}"
CUR="$(git remote get-url origin 2>/dev/null || true)"
if [ -n "$CUR" ] && [ "$CUR" != "$URL" ] && [ "$FORCE" != "1" ]; then
  echo "[upload] origin 已经是 $CUR，与目标 $URL 不同。"
  echo "         确认要改的话加 --force-remote"
  exit 1
fi
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$URL"
else
  git remote add origin "$URL"
fi
echo "[upload] 推送到 $URL"

# 远端已经有分支时，推到它上面，别平白多出一个分支
REMOTE_BRANCHES="$(git ls-remote --heads origin 2>/dev/null | awk '{print $2}' | sed 's#refs/heads/##' | grep -v '^$' || true)"
if [ -n "$REMOTE_BRANCHES" ] && ! echo "$REMOTE_BRANCHES" | grep -qx "$BRANCH"; then
  ONLY="$(echo "$REMOTE_BRANCHES" | head -1)"
  echo "[upload] 本地分支 $BRANCH 不在远端；远端现有：$(echo $REMOTE_BRANCHES | tr '\n' ' ')"
  echo "[upload] 改推 $ONLY"
  BRANCH="$ONLY"
fi

# 指向 GitHub 时先验一下 SSH 认证；--remote-url 自定义远端（本地镜像/自建 git）时跳过
if [ -z "$REMOTE_URL" ]; then
  if ! ssh -T -o BatchMode=yes -i "${HOME}/.ssh/id_github" "git@${ALIAS}" 2>&1 | grep -q "successfully authenticated"; then
    echo "[upload] SSH 认证没通过：公钥还没加到仓库的 Deploy keys，或没勾 Allow write access"
    exit 1
  fi
fi

git push -u origin "HEAD:refs/heads/$BRANCH"
rc=$?
if [ $rc -eq 0 ]; then
  echo "[upload] 完成。"
  if [ -n "$REPO" ]; then
    echo "[upload] 地址：https://github.com/$REPO"
  fi
else
  echo "[upload] 推送失败 rc=$rc（远端仓库不存在？部署密钥没法建仓，需在 GitHub 页面先建好）"
fi
exit $rc
