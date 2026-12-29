"""暫時：查法人買賣超與融資融券的官方資料從哪天開始、欄位長怎樣。"""
import json, re, sys
from datetime import date
import kline
from kline import Client, Unexpected, Blocked

T = "https://www.twse.com.tw/rwd/zh/"
P = "https://www.tpex.org.tw/www/zh-tw/"
U = {
 "T86": T + "fund/T86?date={d:%Y%m%d}&selectType=ALLBUT0999&response=json",
 "TWT38U": T + "fund/TWT38U?date={d:%Y%m%d}&response=json",
 "TWT44U": T + "fund/TWT44U?date={d:%Y%m%d}&response=json",
 "TWT43U": T + "fund/TWT43U?date={d:%Y%m%d}&response=json",
 "MARGN": T + "marginTrading/MI_MARGN?date={d:%Y%m%d}&selectType=ALL&response=json",
 "o3": P + "insti/dailyTrade?type=Daily&sect=EW&date={d:%Y/%m/%d}&response=json",
 "omargin": P + "margin/balance?date={d:%Y/%m/%d}&response=json",
}
D = {
 "T86": "2026-12-29 2026-12-28 2017-12-18 2017-12-15 2014-12-01 2014-11-28 2012-05-02 2012-04-30",
 "TWT38U": "2026-12-28 2012-04-30 2005-01-03 2004-12-17 2004-12-16 2004-06-01",
 "TWT44U": "2012-04-30 2005-01-03 2004-12-17 2004-12-16",
 "TWT43U": "2012-04-30 2005-01-03 2004-12-17 2004-12-16",
 "MARGN": "2026-12-29 2026-12-28 2012-05-02 2004-02-11 2001-01-02",
 "o3": "2026-12-29 2026-12-28 2018-01-15 2018-01-12 2014-12-01 2014-11-28 2012-05-02 2008-01-02 2007-07-02 2007-04-23 2007-04-20 2007-04-19 2007-01-03 2006-01-03",
 "omargin": "2026-12-29 2026-12-28 2012-05-02 2008-01-02 2007-07-02 2007-01-03 2006-01-03 2004-02-11 2003-08-01 2003-01-02 2001-01-02 1999-01-05",
}
c = Client(tries=2, backoff=20)
def show(name, d):
    try:
        t = c.get(U[name].format(d=d), lambda t: t)
    except (Unexpected, Blocked) as e:
        print("##", name, d, "ERR", str(e)[:160]); return
    try: j = json.loads(t)
    except ValueError: print("##", name, d, "NOTJSON", t[:200]); return
    print("##", name, d, "| stat", j.get("stat"), "| date", j.get("date"), "| title", j.get("title"))
    for tb in j.get("tables") or [j]:
        rows = tb.get("data") or []
        print("   table", tb.get("title"), tb.get("date"), "rows", len(rows), "fields", json.dumps(tb.get("fields"), ensure_ascii=False), "groups", json.dumps(tb.get("groups"), ensure_ascii=False)[:500])
        for r in rows[:2]: print("     ", json.dumps(r, ensure_ascii=False))
        for r in rows:
            if str(r[0]).strip() in ("2330","6488","5347","1101") or str(r[1]).strip() in ("2330","1101"): print("     *", json.dumps(r, ensure_ascii=False))
    n = j.get("notes") or [x for tb in j.get("tables") or [] for x in (tb.get("notes") or [])]
    print("   notes", json.dumps(n, ensure_ascii=False)[:900])
for k, ds in D.items():
    for d in ds.split(): show(k, date.fromisoformat(d))
def page(u, pat):
    try: t = c.get(u, lambda t: t)
    except (Unexpected, Blocked) as e: print("@@", u, "ERR", str(e)[:120]); return
    print("@@", u, len(t))
    for m in sorted(set(re.findall(pat, t)))[:120]: print("   ", m)
for p in ("trading/foreign/t86", "trading/foreign/twt38u", "trading/foreign/twt44u", "trading/foreign/twt43u", "trading/margin/mi-margn"):
    page(f"https://www.twse.com.tw/zh/{p}.html", r"[^<>\n]{0,40}自民國[^<>\n]{0,60}")
for u in ("https://www.tpex.org.tw/zh-tw/mainboard/trading/major-institutional/detail/day.html", "https://www.tpex.org.tw/zh-tw/mainboard/trading/margin-trading/transactions.html"):
    page(u, r"[^<>\n]{0,40}民國[^<>\n]{0,60}")
page("https://www.tpex.org.tw/zh-tw/esb/trading/info/pricing.html", r'href="[^"]*/esb/[^"]*"[^>]*>[^<]*')
page("https://www.tpex.org.tw/robots.txt", r".+"); page("https://www.twse.com.tw/robots.txt", r".+")
print(c.requests, kline.DELAY)
