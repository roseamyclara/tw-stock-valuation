"""暫時：各時期各抓一天，看解析對不對。"""
from datetime import date
import kline as K, chips
c = K.Client(tries=4, backoff=8)
for key, days in {"of": "2004-06-01 2004-12-01 2005-06-01 2006-12-29 2007-01-02 2007-04-20 2007-04-23 2009-06-01 2014-11-28", "om": "2003-08-01 2003-10-01 2003-12-01 2004-03-01 2004-07-01 2004-12-01 2005-06-01 2006-06-01"}.items():
    for d in days.split():
        d = date.fromisoformat(d)
        try: r = chips.fetch_day(c, key, d)
        except Exception as e: print(key, d, "ERR", repr(e)[:300]); continue
        print(key, d, r and len(r), r and {k: r.get(k) for k in ("5347", "5483", "8069", "1565")})
def raw(d):
    u = chips.URLS["om_2003"].format(roc=d)
    try: t = c.get(u, lambda t: t)
    except Exception as e: print(e); return
    rows = [r for r in chips.page_rows(t) if r]; print(d, len(t), len(rows))
    for r in rows[:14] + [x for x in rows if any(v.startswith("5347") for v in x)][:3]: print("  ", r[:24])
raw("920801")
