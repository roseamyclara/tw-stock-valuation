#!/bin/bash
# 用法：loop.sh <script> <輪數> <每輪分鐘>；每輪結束就 commit，避免中斷時白抓
git config user.name "github-actions[bot]"; git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for i in $(seq 1 $2); do
  python relations_tools/$1 $3 | tee /tmp/out.txt
  git add relations_raw; git diff --staged --quiet || git commit -q -m "關聯資料 $1 第 $i 輪"
  for k in 1 2 3 4; do git pull -q --rebase origin feat/relations-data && git push -q && break; sleep $((k*7)); done
  grep -q "剩 0" /tmp/out.txt && break
done; true
