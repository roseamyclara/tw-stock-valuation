"""暫時：補停牌前、轉上櫃時漏掉的上櫃價格。python patch_kline.py walk|probe"""
import json, sys, time
from datetime import date
from pathlib import Path
import kline as K
# 代號: (從哪個月往前, 到哪個月)；終點是官方掛牌月，1994 以前沒有資料
WALK = {"5321": ("2007-03", "1996-12"), "6130": ("2011-12", "2002-03"), "4413": ("2006-11", "1999-07"), "5302": ("1995-10", "1994-01"),
        "5301": ("1995-03", "1994-01"), "5011": ("2003-11", "1999-05"), "6190": ("2002-08", "1998-02"), "4111": ("2002-08", "1999-03"),
        "6122": ("2002-01", "2000-07"), "3402": ("2007-07", "2007-01"), "3206": ("2007-07", "2007-01"), "3294": ("2007-07", "2007-04"),
        "8040": ("2007-07", "2007-04"), "3303": ("2007-07", "2007-05"), "8234": ("2007-07", "2007-06"), "1582": ("2007-07", "2007-01")}
c = K.Client(); t0 = time.time()
if sys.argv[1] == "walk":
    out = {}
    for code, (a, b) in WALK.items():
        rows, ym = {}, a
        while ym >= b:
            rows.update(c.month(code, date.fromisoformat(ym + "-01"))); ym = K.prev_month(ym)
        out[code] = dict(sorted(rows.items()))
        print("walk", code, a, b, len(rows), min(rows, default="-"), max(rows, default="-"), round(time.time() - t0), flush=True)
    Path("../patch_kline.json").write_text(json.dumps(out, separators=(",", ":")))
else:
    lat = {r["c"]: r for r in json.loads((K.DATA_DIR / "latest.json").read_text())}; hit = []; q = 0
    for p in sorted((K.OUT / "d").glob("*.json")):
        r = K.decode_base(json.loads(p.read_text())); d, m, _ = r[0]
        if m != "o" or lat.get(p.stem, {}).get("m") == "otc": continue
        k = int(d[:4]) * 12 + int(d[5:7]) - 1
        for n in (30, 36, 48, 60, 72, 84, 96):
            x = k - n
            if x < 1995 * 12: break
            q += 1; g = c.month(p.stem, date(x // 12, x % 12 + 1, 1))
            if g: hit.append((p.stem, d, min(g), len(g))); print("hit", hit[-1], flush=True)
    print("probe", q, "次，還有資料", hit, round(time.time() - t0))
