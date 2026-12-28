"""暫時：上線中的 K 線（docs 換成 main 的）再對官方報表抽查。"""
import json, random, sys
from datetime import date
import kline as K
c = K.Client()
Y = K.read_year("2026")
base = {p.stem: {d: (m, r) for d, m, r in K.decode_base(json.loads(p.read_text()))} for p in sorted((K.OUT / "d").glob("*.json"))}
print("檔", len(base))
# 1 今天三個市場
D = date(2026, 12, 28)
for m in "loe":
    off = c.day(m, D) or {}
    mine = {k: v[D.isoformat()] for k, v in Y.items() if D.isoformat() in v}
    site = K.site_codes()
    n = bad = miss = 0; ex = []
    for code, (name, row) in off.items():
        if code not in site or not row: continue
        r = mine.get(code)
        if not r or r[0] != m: miss += 1; ex.append((code, name, row, r)); continue
        n += 1
        a, b = list(row), list(r[1])
        if m == "e": a, b = a[1:], b[1:]
        if a != b: bad += 1; ex.append((code, name, row, r))
    extra = [k for k, v in mine.items() if v[0] == m and not (off.get(k) or [0, None])[1]]
    print("今天", m, "官方有成交", n + miss, "相符", n - bad, "不同", bad, "缺", miss, "多", extra[:10], ex[:8], flush=True)
# 2 每檔抽一個 2007-07 以前的上櫃月份
old = {k: {d: r for d, (m, r) in v.items() if m == "o" and d < "2007-07-01"} for k, v in base.items()}
old = {k: v for k, v in old.items() if v}
rnd = random.Random(1228); days = same = 0; ex = []; err = []
for i, (code, v) in enumerate(old.items()):
    ym = rnd.choice(sorted({d[:7] for d in v}))
    try: off = c.month(code, date(int(ym[:4]), int(ym[5:]), 1))
    except Exception as e: err.append((code, ym, str(e)[:80])); continue
    mine = {d: r for d, r in v.items() if d[:7] == ym}
    for d in sorted(set(off) | set(mine)):
        days += 1
        if off.get(d) == mine.get(d): same += 1
        else: ex.append((code, d, off.get(d), mine.get(d)))
    if i % 100 == 99: print(i + 1, days, same, len(ex), flush=True)
print("舊上櫃抽查", len(old), "檔月", "日", days, "相符", same, "不同", len(ex), ex[:20], "錯誤", err[:10], flush=True)
# 3 更早還有沒有：起點往前 5、8、12、18、24 個月
def back(ym, n):
    k = int(ym[:4]) * 12 + int(ym[5:]) - 1 - n
    return date(k // 12, k % 12 + 1, 1)
found = []; err = []; q = 0
for i, (code, v) in enumerate(old.items()):
    if [m for d, (m, r) in sorted(base[code].items())[:1]] != ["o"]: continue
    s = min(v)[:7]
    for n in (5, 8, 12, 18, 24):
        d = back(s, n)
        if d.year < 1994: continue
        q += 1
        try: r = c.month(code, d)
        except Exception as e: err.append((code, d.isoformat(), str(e)[:80])); continue
        if r: found.append((code, s, min(r), len(r)))
    if i % 100 == 99: print(i + 1, q, found[:5], flush=True)
print("往前再查", q, "次，還有資料的", len(found), found[:40], "錯誤", len(err), err[:10])
