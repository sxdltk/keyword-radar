#!/usr/bin/env bash
# 把仓库默认分支改成 main，并清理旧分支
#
# 前提：主机上有可用的 GitHub 凭据
#   gh auth login 登录过的 gh，或环境变量 GH_TOKEN / GITHUB_TOKEN
# 权限：fine-grained PAT 需要 Repository permissions -> Administration: Read and write
#       （只勾这一个仓库即可；部署密钥做不到改仓库设置）
#
# 用法： bash deploy/github-default-branch.sh [账号/仓库]
set -u

REPO="${1:-sxdltk/keyword-radar}"
NEW="main"
OLD=""   # 要清理的旧分支名，留空则自动找"除默认分支以外的另一个分支"
FROM_DB=0
DO_CLEAR=0
if [ "${1:-}" = "--from-db" ]; then
  FROM_DB=1
  REPO="${2:-sxdltk/keyword-radar}"
  shift 2 || true
elif [ "${1:-}" = "--from-db-clear" ]; then
  FROM_DB=1
  DO_CLEAR=1
  REPO="${2:-sxdltk/keyword-radar}"
  shift 2 || true
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="${KR_DATA_DIR:-$(dirname "$HERE")/data}"
DB="$DATA/keyword_radar.sqlite3"

pick_token() {
  if [ -n "${GH_TOKEN:-}" ]; then printf '%s' "$GH_TOKEN"; return; fi
  if [ -n "${GITHUB_TOKEN:-}" ]; then printf '%s' "$GITHUB_TOKEN"; return; fi
  gh auth token 2>/dev/null || true
}

T="$(pick_token)"
if [ -z "$T" ] && [ "$FROM_DB" = "1" ]; then
  T="$(python3 "$HERE/github-token-from-db.py" "$DB" 2>/dev/null || true)"
  [ -n "$T" ] && echo "[branch] 已从平台设置里读到 GitHub Token"
fi
if [ -z "$T" ]; then
  echo "[branch] 没有可用凭据，两条路选一条："
  echo "  A) 不用给任何令牌：在 GitHub 页面 Settings -> Branches -> Rename branch，把 $OLD 改名为 $NEW"
  echo "  B) 想让我代办：在主机上执行 gh auth login（fine-grained PAT，勾 Administration: Read and write，只选这一个仓库）"
  exit 1
fi

echo "[branch] 改默认分支：$REPO -> $NEW"
code="$(curl -s -o /dev/null -w '%{http_code}' -X PATCH "https://api.github.com/repos/$REPO" \
  -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json" \
  -d "{\"default_branch\":\"$NEW\"}")"
echo "[branch] PATCH default_branch -> $code"

if [ -z "$OLD" ]; then
  OLD="$(curl -s "https://api.github.com/repos/$REPO/branches?per_page=100" \
    -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json" | \
    python3 -c "import json,sys; d=json.load(sys.stdin); print(next((b['name'] for b in d if b['name']!='$NEW'),''))" 2>/dev/null || true)"
fi
if [ -n "$OLD" ]; then
  echo "[branch] 删除旧分支 $OLD"
  code="$(curl -s -o /dev/null -w '%{http_code}' -X DELETE "https://api.github.com/repos/$REPO/branches/$OLD" \
    -H "Authorization: Bearer $T" -H "Accept: application/vnd.github+json")"
  echo "[branch] DELETE branches/$OLD -> $code"
else
  echo "[branch] 没有需要清理的旧分支"
fi

echo "[branch] 当前默认分支："
curl -s "https://api.github.com/repos/$REPO" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('default_branch'))"

if [ "$DO_CLEAR" = "1" ]; then
  python3 "$HERE/github-token-clear.py" "$DB"
fi
