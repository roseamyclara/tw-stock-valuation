#!/bin/bash
# loop.sh <輪數> <每輪分鐘> <期別,興櫃期別>
git config user.name "github-actions[bot]"; git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for i in $(seq 1 $1); do
  python -I tools/pdf.py $2 $3 | tee /tmp/out.txt
  git add raw; git diff --staged --quiet || git commit -q -m "合約負債附註 PDF $3 第 $i 輪"
  for k in 1 2 3 4 5; do git pull -q --rebase origin data/contract-notes && git push -q origin HEAD:data/contract-notes && break; sleep $((k*7)); done
  grep -q "剩 0 " /tmp/out.txt && break
done; true
