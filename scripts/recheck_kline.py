"""暫時：每檔最早一筆和官方掛牌日對照，找出停牌之前漏補的。"""
import json
import kline as K
c = K.Client()
K.DELAY.setdefault("openapi.twse.com.tw", 2); 
def grab(url):
    d = c.get(url, json.loads); print(url, len(d), list(d[0].items())[:30], flush=True); return d
def iso(s):
    s = "".join(ch for ch in str(s) if ch.isdigit())
    if len(s) == 8: return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if len(s) in (6, 7): return f"{int(s[:-4])+1911}-{s[-4:-2]}-{s[-2:]}"
Y = K.read_year("2026"); first = {}
for code in K.site_codes():
    p = K.OUT / "d" / f"{code}.json"
    rows = [(d, m) for d, m, r in K.decode_base(json.loads(p.read_text()))] if p.exists() else []
    rows += [(d, v[0]) for d, v in Y.get(code, {}).items()]
    for d, m in sorted(rows): first.setdefault(code, {}).setdefault(m, d)
for m, url in (("o", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"), ("l", "https://openapi.twse.com.tw/v1/opendata/t187ap03_L")):
    d = grab(url); ks = d[0].keys()
    ck = next(k for k in ks if k in ("SecuritiesCompanyCode", "公司代號")); lk = next(k for k in ks if k in ("DateOfListing", "上市日期", "上櫃日期"))
    late = []; n = 0; early = []
    for r in d:
        code = r[ck].strip(); L = iso(r[lk]); f = first.get(code, {}).get(m)
        if not L or not f: continue
        L0 = max(L, "2004-02-11") if m == "l" else L; n += 1
        gap = (K.date.fromisoformat(f) - K.date.fromisoformat(L0)).days
        if gap > 7: late.append((code, L, f, gap))
        if gap < -7: early.append((code, L, f, gap))
    print("==", m, "比對", n, "晚於掛牌日", len(late), sorted(late, key=lambda x: -x[3]), "早於", len(early), early[:60], flush=True)
