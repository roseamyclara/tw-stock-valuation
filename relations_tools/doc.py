"""doc.twse.com.tw 電子書：列出股東會文件、下載 PDF。"""
import re, time, requests, sys
from urllib.parse import urljoin
URL = "https://doc.twse.com.tw/server-java/t57sb01"
UA = "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)"
class Doc:
    def __init__(self, gap=1.0):
        self.s = requests.Session(); self.s.headers.update({"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9"})
        self.gap, self.last = gap, 0.0
    def _w(self):
        d = self.gap - (time.monotonic() - self.last)
        if d > 0: time.sleep(d)
        self.last = time.monotonic()
    def _do(self, m, u, **k):
        err = None
        for a in range(4):
            if a: time.sleep(5 * 2 ** a)
            self._w()
            try:
                r = self.s.request(m, u, timeout=120, **k)
                if r.status_code == 200: return r
                err = f"HTTP {r.status_code}"
            except requests.RequestException as e: err = str(e)[:120]
        raise RuntimeError(err)
    def listing(self, code, roc):
        r = self._do("GET", URL, params={"step": 1, "colorchg": 1, "co_id": code, "year": roc, "mtype": "F"})
        t = r.content.decode("big5", "replace")
        if re.search("稍後|過量|頻繁", t[:3000]) and ".pdf" not in t: raise RuntimeError("throttled " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", t))[-120:])
        out = []
        for row in re.findall(r"<tr.*?</tr>", t, re.S | re.I):
            f = re.search(r"([\w]+\.pdf)", row)
            if not f or row.lower().count("<tr") > 1: 
                if not f: continue
            txt = re.sub(r"\s+", " ", re.sub("<[^>]+>|&nbsp;", " ", row)).strip()
            d = re.findall(r"(\d{3}/\d\d/\d\d) \d\d:\d\d:\d\d", txt)
            out.append((f.group(1), txt[-200:], d[-1] if d else ""))
        return out
    def pdf(self, code, fn):
        r = self._do("POST", URL, data={"step": "9", "kind": "F", "co_id": code, "filename": fn, "colorchg": "1"})
        t = r.content.decode("big5", "replace")
        m = re.search(r"""href=["'](/pdf/[^"']+\.pdf)["']""", t, re.I)
        if not m: raise RuntimeError("no pdf link: " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", t))[:120])
        r = self._do("GET", urljoin("https://doc.twse.com.tw", m.group(1)))
        if not r.content.startswith(b"%PDF"): raise RuntimeError("not pdf")
        return r.content
