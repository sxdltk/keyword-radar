#!/usr/bin/env bash
# 一键收回这台机器上的 GitHub 凭据（主机侧全部清理）
#
# 清理内容：
#   - 删除部署密钥 ~/.ssh/id_github(+pub)
#   - 移除 ~/.ssh/config 里的 github 别名
#   - gh 登录状态（gh auth logout）
#   - ~/.git-credentials 里的 token
#   - 仓库 remote URL 里可能残留的 token（https://user:token@github.com/...）
#
# 还要你手动做一件事：去 GitHub 仓库 Settings -> Deploy keys 删掉对应条目
set -u

ALIASES="github-kr github"
echo "[unlock] 清理部署密钥"
rm -f "${HOME}/.ssh/id_github" "${HOME}/.ssh/id_github.pub"
for a in $ALIASES; do
  if [ -f "${HOME}/.ssh/config" ]; then
    sed -i "/^Host ${a}$/,/^$/d" "${HOME}/.ssh/config"
  fi
done
rm -f "${HOME}/.git-credentials"

echo "[unlock] 退出 gh 登录"
gh auth logout --hostname github.com >/dev/null 2>&1 || true
rm -rf "${HOME}/.config/gh"

echo "[unlock] 清理 remote URL 里可能残留的 token"
for d in "$(pwd)" ${KR_DIRS:-}; do
  [ -d "$d/.git" ] || continue
  url="$(git -C "$d" remote get-url origin 2>/dev/null || true)"
  case "$url" in
    *://*@*)
      git -C "$d" remote set-url origin "$(printf '%s' "$url" | sed -E 's#(https?://)[^/@]*@#\1#')"
      echo "[unlock] 已清理 $d 的 origin"
      ;;
  esac
done

echo
echo "[unlock] 主机侧已清理。请再去 GitHub 仓库 Settings -> Deploy keys 删除对应条目。"
echo "[unlock] 重新启用时：bash deploy/github-setup.sh"
