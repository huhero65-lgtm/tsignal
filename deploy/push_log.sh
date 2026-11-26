#!/usr/bin/env bash
# 把一份记录追加到 deploy-log 分支（logs/<文件名>，并覆盖 latest.md）。在 GitHub Actions 里运行，需要 TOKEN。
set -euo pipefail
src="$1"; name="$2"
work=$(mktemp -d)
cp "$src" "$work/report.md"
cd "$work"
git init -q && git config user.name "deploy-bot" && git config user.email "deploy-bot@users.noreply.github.com"
git remote add origin "https://x-access-token:${TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
for i in 1 2 3; do
  if git fetch -q --depth 1 origin deploy-log 2>/dev/null; then git checkout -q -B deploy-log FETCH_HEAD; else git checkout -q --orphan deploy-log; fi
  mkdir -p logs && cp report.md "logs/$name" && cp report.md latest.md
  git add logs latest.md && git commit -q -m "记录 $name"
  git push -q origin deploy-log && exit 0
  sleep 3
done
echo "写 deploy-log 失败"; exit 1
