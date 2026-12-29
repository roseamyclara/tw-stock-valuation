"""策略回測「合約負債年增」（fin-<季>.json 第 5 欄）依新的合約負債重算；其他欄不動。"""
import sys; sys.path.insert(0, sys.argv[1] + "/scripts")
import conditions as N
from util import read_json
codes = N.K.site_codes(); con = {}
def get(p): return con.setdefault(p, N.contract_from_site(p)) if p not in con else con[p]
for f in sorted(N.OUT.glob("fin-*.json")):
    p = f.stem[4:]
    if p < "2025Q1": continue
    rows = read_json(f); cur, prev = get(p), get(f"{int(p[:4]) - 1}{p[4:]}"); up = add = gone = 0
    for c in codes:
        g = N.growth(cur.get(c), prev.get(c)); r = rows.get(c)
        if r is None:
            if g is not None: rows[c] = [None, None, None, None, g]; add += 1
        elif r[4] != g:
            if r[4] is None: add += 1
            elif g is None: gone += 1
            else: up += 1
            r[4] = g
    N.dump(f.stem, rows, codes); print(p, "新增", add, "改變", up, "變空白", gone)
N.write_index()
