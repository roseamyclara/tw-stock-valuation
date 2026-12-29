"""財報有提到合約負債但沒有文字金額的：列出要看畫面的頁"""
import sys, json, glob, os, re
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, sys.argv[1] + "/scripts")
import contract_notes as N
man = json.load(open(HERE + "/tools/manual.json")); out = []
for f in sorted(glob.glob(HERE + "/raw/pdf/*/*.json")):
    c, p = os.path.basename(f)[:-5], f.split("/")[-2]; d = json.load(open(f))
    if "d" not in d or f"{c}-{p}" in man: continue
    pages = [(k, N.tidy(x)) for k, x in d["d"]]; use = [(k, x) for k, x in pages if N.mentions(x) and not N.no_balance(x)]
    if not use: continue
    r = N.read_contract([x for _, x in use], N.unit_factor([u for _, u in d["units"]] + [x for _, x in pages]))
    end = p[:4] + {"1": "-03-31", "2": "-06-30", "3": "-09-30", "4": "-12-31"}[p[5]]
    if r["dates"].get(end) or r["none"]: continue
    ks = [k for k, x in use if re.search("合約負債[^。]{0,60}如下|合約負債:?\\(?[^。]{0,8}$|合約負債[^。]{0,40}(列|為)", N.squeeze(x))]
    print(c, p, "頁", ks, "全部", [k for k, _ in use], r["conflicts"][:2], [b["why"] for b in r["bad"]][:3]); out += [f"{c}:{p}:{k}" for k in ks[:3]]
open(HERE + "/tools/shots.txt", "w").write("\n".join(sorted(set(out))) + "\n")
