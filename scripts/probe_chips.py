"""暫時：上櫃 2014-12 以前的法人、2007 以前的融資融券在哪個官方頁面。"""
import re
from kline import Client, Unexpected, Blocked
c = Client(tries=3, backoff=8)
def get(u):
    try: return c.get(u, lambda t: t)
    except (Unexpected, Blocked) as e: print("@@", u, "ERR", str(e)[:120]); return ""
B = "https://www.tpex.org.tw"
t = get("https://www.twse.com.tw/robots.txt"); print(t)
seen = set()
for p in ("/zh-tw/mainboard/trading/major-institutional/detail/day.html", "/zh-tw/mainboard/trading/margin-trading/transactions.html", "/zh-tw/esb/trading/info/pricing.html"):
    t = get(B + p); print("@@", p, len(t))
    i = t.find("開始提供")
    print(t[max(0, i - 1500): i + 1500] if i > 0 else "no note")
    for h in re.findall(r'href="([^"]+)"[^>]*title="[^"]*民國[^"]*"', t): seen.add(h)
    if "esb" in p:
        for m in sorted(set(re.findall(r'href="(/zh-tw/[^"]*)"[^>]*>\s*([^<]*)', t))): print("   ", m)
print(seen)
for h in sorted(seen):
    u = h if h.startswith("http") else B + h
    if not u.startswith(B): print("other host", u); continue
    t = get(u); print("@@@", u, len(t))
    i = t.find("<form"); print(t[i:i+2500] if i > 0 else t[:1500])
    print(re.findall(r'<script[^>]*src="([^"]+)"', t)); print([s[:1500] for s in re.findall(r'<script>(.*?)</script>', t, re.S)][:6])
