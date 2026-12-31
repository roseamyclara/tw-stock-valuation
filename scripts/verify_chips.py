"""暫時：把整理好的網站資料和官方頁面重新查到的數字逐檔比對（每種資料、每年抽一天），並檢查格式。"""
import json, random, sys
from datetime import date
import kline as K, chips
from chips import OUT, lots

codes = K.site_codes()
idx = json.loads((OUT / "index.json").read_text())
print({k: idx[k] for k in ("asOf", "start", "years", "done")}, "noBase", len(idx["noBase"]))
base = {p.stem: json.loads(p.read_text()) for p in (OUT / "d").glob("*.json")}
year = {y: chips.read_year(y) for y in idx["years"]}
site = {c: chips.decode(base[c]) if c in base else {} for c in codes}
for y in year.values():
    for c, r in y.items(): site[c].update(r)
print("檔數", sum(bool(r) for r in site.values()), "筆數", sum(map(len, site.values())))
bad = [(c, d, r) for c, x in site.items() for d, r in x.items() if (r[3] or 0) < 0 or (r[4] or 0) < 0 or (r[0] is None) != (r[2] is None) or (r[3] is None) != (r[4] is None)]
print("負餘額或缺欄", len(bad), bad[:5])
big = sorted(((abs(v), c, d) for c, x in site.items() for d, r in x.items() for v in r[:3] if v), reverse=True)[:5]
print("最大買賣超", big)
rnd = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
c = K.Client(tries=4, backoff=10)
days = chips.trading_days()
total = wrong = 0
failed = []
# 補歷史時一度讀不出來的兩天，和各官方報表換格式前後的頭幾天，都固定核對
EXTRA = {"of": ["2004-06-01", "2006-12-26", "2006-12-27", "2006-12-29"], "om": ["2003-08-01", "2006-12-29"],
         "lf": ["2004-12-17", "2012-04-30", "2012-05-02"], "lm": ["2004-02-11"]} if len(sys.argv) < 2 or sys.argv[1] == "7" else {}
def compare(label, d, official, at, market):
    global total, wrong
    n = w = 0
    for code, want in official.items():
        if code not in codes: continue
        got = site[code].get(d)
        if got is None:
            if chips.market_days(code).get(d) == market: w += 1; print("   缺", label, d, code, want)
            continue
        n += 1
        if [got[i] for i in at] != want: w += 1; print("   不符", label, d, code, got, want)
    total += n; wrong += w
    print(f"{label} {d}：比對 {n} 檔，不符 {w}")
for key in chips.START:
    lo, hi = idx["start"][key[0]][key[1]], idx["asOf"][key[1]]
    if not lo: continue
    for y in range(int(lo[:4]), int(hi[:4]) + 1):
        pool = [d for d in days if lo <= d <= hi and d[:4] == str(y)]
        if not pool: continue
        for d in dict.fromkeys([rnd.choice(pool)] + [x for x in EXTRA.get(key, []) if x[:4] == str(y)]):
          try:
            got = chips.fetch_day(c, key, date.fromisoformat(d)) or {}
          except (K.Blocked, K.Unexpected) as exc:
            failed.append((key, d)); print("   讀不到", key, d, str(exc)[:80]); continue
          if not got: failed.append((key, d)); print("   官方回空", key, d); continue
          if key[1] == "f": compare(key, d, {k: [lots(v) for v in x] for k, x in got.items()}, (0, 1, 2), key[0])
          else: compare(key, d, got, (3, 4), key[0])
# 另一份官方報表交叉核對：T86 時期的外資欄對「外資及陸資買賣超彙總表」
for y in range(2013, 2027):
    pool = [d for d in days if d[:4] == str(y) and idx["start"]["l"]["f"] and idx["start"]["l"]["f"] <= d <= idx["asOf"]["f"]]
    if not pool: continue
    d = rnd.choice(pool)
    got = c.get(chips.URLS["TWT38U"].format(d=date.fromisoformat(d)), lambda t: chips.parse_one(t, date.fromisoformat(d))) or {}
    compare("TWT38U", d, {k: [lots(v)] for k, v in got.items()}, (0,), "l")
print(f"合計比對 {total} 檔次，不符 {wrong}")
print("沒比到", failed)
sys.exit(1 if wrong or len(failed) > 5 else 0)
