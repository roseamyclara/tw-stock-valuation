"""暫時：仁新、圓祥逐檔逐月的興櫃與上櫃行情。"""
import json, sys
import kline as K
c = K.Client(tries=4)
K.DELAY["www.tpex.org.tw"] = 3.0
raw = {}
def keep(t):
    return K._json(t)
for code, y, m in (("6696", 2026, 12), ("6945", 2026, 6)):
    empty = 0
    while empty < 5 and y >= 2015:
        u = f"https://www.tpex.org.tw/www/zh-tw/emerging/historical?date={y}/{m:02d}/01&code={code}&response=json"
        try:
            d = c.get(u, keep)
        except Exception as e:
            print("FAIL", code, y, m, e, flush=True); d = {}
        tabs = [t for t in d.get("tables", []) if t.get("data")]
        empty = 0 if tabs else empty + 1
        print("ROW", json.dumps([code, f"{y}-{m:02d}", d.get("stat"), [[t.get("title"), t.get("fields"), t["data"]] for t in tabs]], ensure_ascii=False), flush=True)
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
for m in range(6, 13):
    u = f"https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6945&date=2026/{m:02d}/01&response=json"
    d = c.get(u, keep)
    print("OTC", json.dumps(["6945", f"2026-{m:02d}", d.get("stat"), d.get("tables")], ensure_ascii=False), flush=True)
