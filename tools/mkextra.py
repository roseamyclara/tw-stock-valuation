"""有附註數字的上市櫃公司：再抓上一季（算季增率）"""
import re, sys, json
rows = {r["c"]: r for r in json.load(open("codes.json"))}
c = [l.split()[0] for l in open("/tmp/r.txt") if " ok " in l]
c = sorted({x for x in c if rows[x]["m"] != "esb" and x != "2317"}, key=lambda x: -(rows[x]["cap"] or 0))
fix = ["2317:2026Q1", "2317:2026Q2"]
open("tools/extra.txt", "w").write(" ".join(fix * 5 + [x + ":2026Q2" for x in c]) + "\n"); print(len(c))
