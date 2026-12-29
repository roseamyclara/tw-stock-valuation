"""暫時：上櫃較早資料的實際內容。"""
import re
import kline
from kline import Client, Unexpected, Blocked
kline.DELAY["hist.tpex.org.tw"] = 2.0
c = Client(tries=4, backoff=8)
def get(u):
    try: return c.get(u, lambda t: t)
    except (Unexpected, Blocked) as e: print("@@", u, "ERR", str(e)[:120]); return ""
B = "https://www.tpex.org.tw/www/zh-tw/"; H = "https://hist.tpex.org.tw/Hist/STOCK/"
for d in ("2014/11/28", "2012/05/02", "2008/01/02", "2007/04/23", "2007/04/20"):
    t = get(B + f"insti/dailyTradeHis?type=Daily&cate=EW&date={d}&response=json"); print("@@@", d, len(t), t[:1100]); 
    i = t.find('"5347"'); print("   *", t[i-2:i+250])
t = get(H + "3INSTI/3INSTITRAQRY.HTML"); i = t.find("function ChkInput"); print(t[i:i + 2200]); print(t[-900:])
def cells(t, code):
    for r in re.split(r"(?i)<tr", t):
        x = [re.sub(r"<[^>]*>|&nbsp;", "", v).strip() for v in re.split(r"(?i)<td", r)[1:]]
        if x and x[0].split(">")[-1].strip() == code or (x and code in x[0]): return x
def cl(t):
    rows = []
    for r in re.split(r"(?i)<tr", t)[1:]:
        rows.append([re.sub(r"<[^>]*>|&nbsp;", "", ">" .join(v.split(">")[1:]) if ">" in v else v).strip() for v in re.split(r"(?i)<td", r)[1:]])
    return rows
for u in ("3INSTI/DAILY_TRADE/BIGD_930601S_N.html", "3INSTI/DAILY_TRADE/BIGD_940103S_N.html", "3INSTI/DAILY_TRADE/BIGD_951229S_N.html", "3INSTI/DAILY_TRADE/BIGD_960102S_N.html", "3INSTI/DAILY_TRADE/BIGD_960420S_N.html", "3INSTI/DAILY_TRADE/BIGD_930601.html", "3INSTI/DAILY_TRADE/BIGD_940103.html", "3INSTI/DAILY_TRADE/BIGD_950101S_N.html",
          "MARGIN_TRADING/MARGIN_BALANCE/RSTA3106_920801.html", "MARGIN_TRADING/MARGIN_BALANCE/RSTA3106_940103.html", "MARGIN_TRADING/MARGIN_BALANCE/RSTA3106_951229.html"):
    t = get(H + u); print("@@@", u, len(t)); 
    if not t: continue
    rows = cl(t)
    for r in rows[:7] + [x for x in rows if x and x[0] == "5347"]: print("   ", r)
