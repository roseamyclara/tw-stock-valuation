#!/bin/bash
# 在最新 main 上重做分支：程式改動照搬，資料用 apply.py 重套。用法：rebuild.sh <repo> "<commit 訊息>"
set -e; cd "$1"
git add -A scripts .github docs/assets docs/index.html; git commit -q -m wip || true
git fetch -q --depth 1000 origin main:refs/remotes/origin/main
base=$(git merge-base origin/main HEAD)
git diff --binary $base HEAD -- scripts .github docs/assets docs/index.html README.md > /tmp/code.patch
git reset -q --hard origin/main
git apply --3way --index /tmp/code.patch
python3 -W ignore /home/claude/notes/tools/apply.py . 
[ -f /home/claude/notes/tools/after.sh ] && bash /home/claude/notes/tools/after.sh "$1"
(cd scripts && python3 build_records.py)
git add -A; git commit -q -m "$2" -m "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
git diff --stat origin/main HEAD | tail -1
