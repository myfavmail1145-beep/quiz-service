#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

OWNER="myfavmail1145-beep"
REPO="quiz-service"
BRANCH="main"

if [ -z "${GITHUB_TOKEN:-}" ]; then
  echo "请先设置 GITHUB_TOKEN（需要 repo 与 packages 写权限）。" >&2
  echo "用法：GITHUB_TOKEN=ghp_xxx ./scripts/github_release.sh" >&2
  exit 1
fi

# 初始化 git 身份与仓库（已存在则跳过）
git init -b "$BRANCH" >/dev/null 2>&1 || true
git config user.name "$OWNER"
git config user.email "$OWNER@users.noreply.github.com"

# 创建私有仓库（已存在会返回 422，可忽略）
tmp=$(mktemp)
code=$(curl -sS -o "$tmp" -w '%{http_code}' \
  -X POST -H "Authorization: token $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" \
  https://api.github.com/user/repos \
  -d "{\"name\":\"$REPO\",\"private\":true,\"description\":\"ZIP 题库服务（选择/填空/简答/动手）\"}")
rm -f "$tmp"
if [ "$code" != "201" ] && [ "$code" != "422" ]; then
  echo "创建仓库失败（HTTP $code）。" >&2
  exit 1
fi

git remote remove origin 2>/dev/null || true
git remote add origin "https://$OWNER:$GITHUB_TOKEN@github.com/$OWNER/$REPO.git"

git add -A
if ! git diff --cached --quiet; then
  git commit -m "quiz-service: ZIP 题库服务与 Compose/GHCR 发布"
fi
git push -u origin "$BRANCH"

# 推送后移除含令牌的远端地址，避免令牌留在 git config 中
git remote set-url origin "https://github.com/$OWNER/$REPO.git"
echo "已推送到 https://github.com/$OWNER/$REPO ，GitHub Actions 将开始构建镜像。"
