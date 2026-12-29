"""暫時：上櫃 2004～2006 法人網頁檔長怎樣。"""
from datetime import date
import kline as K, chips
c = K.Client(tries=2, backoff=5)
for d in ("930601", "940103", "951229"):
    try: t = c.get(chips.URLS["of_2004"].format(roc=d), lambda t: t)
    except Exception as e: print(d, e); continue
    rows = [r for r in chips.page_rows(t) if r]; print(d, len(t), len(rows)); print(repr(t[:1500]))
    for r in rows[:8] + [x for x in rows if x[0] in ("5347", "5483")]: print("  ", len(r), r[:24])
for key, days in {"of": "2004-06-01 2006-12-29", "om": "2003-08-01 2003-12-01 2004-07-01 2004-10-01"}.items():
    for d in days.split():
        d = date.fromisoformat(d)
        try: r = chips.fetch_day(c, key, d)
        except Exception as e: print(key, d, "ERR", repr(e)[:300]); continue
        print(key, d, r and len(r), r and {k: r.get(k) for k in ("5347", "5483", "8069", "1565")})
