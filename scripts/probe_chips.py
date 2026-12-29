"""暫時：上櫃較早的法人與融資融券官方頁面（查詢表單與資料網址）。"""
import re
import kline
from kline import Client, Unexpected, Blocked
kline.DELAY["hist.tpex.org.tw"] = 2.0
c = Client(tries=3, backoff=8)
def get(u, enc=None):
    try: return c.get(u, lambda t: t)
    except (Unexpected, Blocked) as e: print("@@", u, "ERR", str(e)[:120]); return ""
strip = lambda t: re.sub(r"<script>\(function\(\)\{function c.*?</script>|<script type=.module.*?</script>", "", t, flags=re.S)
B = "https://www.tpex.org.tw"; H = "https://hist.tpex.org.tw"
t = get(B + "/zh-tw/mainboard/trading/major-institutional/3itrade/day.html")
for s in re.findall(r"<script[^>]*>(.*?)</script>", t, re.S): print("SCRIPT", s[:2500])
for u in (B + "/storage/zh-tw/web/stock/3insti/daily_trade/3INSTITRAQRY.HTML?d=20230313",
          H + "/hist/stock/3insti/daily_trade/BIGD_960102S_N.html",
          H + "/Hist/STOCK/3INSTI/3INSTITRA.HTML",
          H + "/Hist/STOCK/MARGIN_TRADING/MARGIN_BALANCE/RSTA3106QRY.HTML", H + "/Hist/STOCK/MARGIN_TRADING/MARGIN_BALANCE/RSTA3106RES.HTML"):
    t = strip(get(u)); print("@@@", u, len(t)); print(t[:4500]); print("....."); print(t[-700:])
t = get(B + "/rsrc/js/main.js"); 
for m in re.finditer(r"3itrade|attr\(.action|/www/|tables-form", t): print("JS", t[max(0, m.start() - 200): m.start() + 300].replace("\n", " "))
for p in ("insti/3itrade?type=Daily&cate=EW&date=2012/05/02&response=json", "insti/3Itrade?type=Daily&cate=EW&date=2012/05/02&response=json"):
    pass
