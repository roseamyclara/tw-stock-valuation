"""暫時：上櫃較早的法人與融資融券官方頁面。"""
import re
import kline
from kline import Client, Unexpected, Blocked
kline.DELAY["hist.tpex.org.tw"] = 2.0
c = Client(tries=3, backoff=8)
def get(u):
    try: return c.get(u, lambda t: t)
    except (Unexpected, Blocked) as e: print("@@", u, "ERR", str(e)[:120]); return ""
B = "https://www.tpex.org.tw"
t = get(B + "/zh-tw/mainboard/trading/major-institutional/detail/day.html")
for m in re.finditer("由此查詢|歷史|民國9[356]年", t): print(t[max(0, m.start() - 300): m.start() + 120].replace("\n", " ")); print("--")
t = get(B + "/zh-tw/sitemap.html")
print([m for m in re.findall(r'href="([^"]*esb[^"]*)"[^>]*>\s*([^<]*)', t)])
for u in (B + "/zh-tw/mainboard/trading/major-institutional/3itrade/day.html", B + "/storage/zh-tw/web/stock/3insti/daily_trade/3itradeHis.htm?d=20230313",
          "https://hist.tpex.org.tw/Hist/STOCK/MARGIN_TRADING/MARGIN_BALANCE/param_3106.HTML"):
    t = get(u); print("@@@", u, len(t))
    i = t.find('id="tables-form"'); print(t[max(0,i-100):i+2500] if i > 0 else t[:5000])
    print(re.findall(r'(?:src|href|action)="([^"]+)"', t)[:60])
P = B + "/www/zh-tw/"
for a in ("insti/3itrade", "insti/3itradeDay", "insti/dailyTradeHis"):
    pass
