import re, time, json
from scrapling.fetchers import FetcherSession
from util import UA
fs = FetcherSession(impersonate=None, stealthy_headers=False, headers={"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9"}, timeout=45, retries=1)
s = fs.__enter__()
def show(name, r, n=1800):
    b = r.body if isinstance(r.body, bytes) else str(r.body).encode()
    try: t = b.decode("utf-8-sig")
    except UnicodeDecodeError: t = b.decode("cp950", "replace")
    print(f"\n===== {name} HTTP {r.status} len {len(b)}")
    return t
def go(name, fn, f=lambda t: t[:1800]):
    try:
        t = show(name, fn()); print(f(t))
    except Exception as e: print(name, "ERR", repr(e)[:300])
    time.sleep(5)
def js(t):
    d = json.loads(t); out = []
    for x in (d.get("tables") or [d]):
        out.append(str({k: v for k, v in x.items() if k not in ("data",)})[:1500])
        out += [json.dumps(r, ensure_ascii=False)[:700] for r in (x.get("data") or [])[:6]]
        out.append(f"rows {len(x.get('data') or [])}")
    return "\n".join(out)
T="https://www.twse.com.tw/rwd/zh/"; O="https://www.tpex.org.tw/www/zh-tw/"
go("TWT49U 2026", lambda: s.get(T+"exRight/TWT49U?startDate=20260701&endDate=20260731&response=json"), js)
go("TWT49U 2003", lambda: s.get(T+"exRight/TWT49U?startDate=20040101&endDate=20041231&response=json"), js)
go("TWT49U detail", lambda: s.get(T+"exRight/TWT49UDetail?STK_NO=2330&T1=20260917&response=json"), lambda t: t[:1500])
go("TWTAUU", lambda: s.get(T+"reducation/TWTAUU?startDate=20260101&endDate=20261226&response=json"), js)
go("TWTAUU 2011", lambda: s.get(T+"reducation/TWTAUU?startDate=20110101&endDate=20111231&response=json"), js)
go("exDailyQ", lambda: s.get(O+"bulletin/exDailyQ?startDate=2026/07/01&endDate=2026/07/31&response=json"), js)
go("exDailyQ 2008", lambda: s.get(O+"bulletin/exDailyQ?startDate=2008/01/01&endDate=2008/12/31&response=json"), js)
go("revivt", lambda: s.get(O+"bulletin/revivt?startDate=2026/01/01&endDate=2026/12/26&response=json"), js)
go("revivt 2013", lambda: s.get(O+"bulletin/revivt?startDate=2013/01/01&endDate=2013/12/31&response=json"), js)
def txt(t):
    i = t.find("<table"); u = re.sub(r"<script.*?</script>|<style.*?</style>", "", t[i:] if i >= 0 else t, flags=re.S)
    u = re.sub(r"</t[dh]>", "|", u); u = re.sub(r"</tr>", "\n", u); u = re.sub(r"<[^>]+>", "", u); u = re.sub(r"&nbsp;|[ \t\r]+", " ", u)
    u = re.sub(r"\n\s*\n+", "\n", u); return u[:3500]
M="https://mopsov.twse.com.tw/mops/web/"
go("t108sb27 page", lambda: s.get(M+"t108sb27"), lambda t: re.sub(r"\s+"," ", " ".join(re.findall(r"<(?:form|input|select|option)[^>]*>[^<]{0,20}", t)))[:3500])
for k, y in (("sii","115"),("rotc","115"),("otc","97"),("rotc","97")):
    go(f"ajax_t108sb27 {k} {y}", lambda: s.post(M+"ajax_t108sb27", data={"encodeURIComponent":"1","step":"1","firstin":"1","off":"1","TYPEK":k,"year":y,"month":"","b_date":"","e_date":"","type":""}), txt)
for k, y in (("sii","114"),("rotc","114")):
    go(f"ajax_t05st09_new {k} {y}", lambda: s.post("https://mopsov.twse.com.tw/server-java/t05st09sub", data={"step":"1","TYPEK":k,"YEAR":y,"first":"","qryType":"1"}), txt)
