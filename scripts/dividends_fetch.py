"""暫時：把股利、除權息參考價、減資的官方報表抓成 div_raw/*.json.gz（可續跑），之後整理用。"""
import gzip, json, sys, time
from pathlib import Path
from bs4 import BeautifulSoup
import kline
from kline import Blocked, Unexpected, Client
from util import ROOT, log

RAW = ROOT / "div_raw"; RAW.mkdir(exist_ok=True)
kline.DELAY["mopsov.twse.com.tw"] = 6.0
kline.DELAY["www.twse.com.tw"] = 5.0
T = "https://www.twse.com.tw/rwd/zh/"; O = "https://www.tpex.org.tw/www/zh-tw/"
MOPS = "https://mopsov.twse.com.tw/mops/web/ajax_t108sb27"
t0 = time.time()

class C(Client):
    form = None
    def text(self, url):
        if not self.form: return super().text(url)
        gap = kline.DELAY["mopsov.twse.com.tw"] - (time.monotonic() - self._last.get("m", -1e9))
        if gap > 0: time.sleep(gap)
        self._last["m"] = time.monotonic(); self.requests += 1
        try: r = self.s.post(url, data=self.form)
        except Exception as e: raise Unexpected(f"連線失敗：{e!r:.120}")
        b = r.body if isinstance(r.body, bytes) else str(r.body).encode()
        t = b.decode("utf-8", "replace")
        if r.status in (307, 403, 429) or "查詢過於頻繁" in t or "Overrun" in t: raise Blocked(f"HTTP {r.status} {self.form}")
        if r.status != 200: raise Unexpected(f"HTTP {r.status}")
        return t

def grid(table):
    """HTML 表格攤平（rowspan、colspan 展開）"""
    out, span = [], {}
    for tr in table.find_all("tr"):
        row, i = [], 0
        cells = tr.find_all(["td", "th"], recursive=False)
        for c in cells:
            while i in span and span[i][0] > 0: row.append(span[i][1]); span[i][0] -= 1; i += 1
            v = " ".join(c.get_text(" ", strip=True).split()); rs, cs = int(c.get("rowspan") or 1), int(c.get("colspan") or 1)
            for _ in range(cs):
                row.append(v)
                if rs > 1: span[i] = [rs - 1, v]
                i += 1
        while i in span and span[i][0] > 0: row.append(span[i][1]); span[i][0] -= 1; i += 1
        out.append(row)
    return out

def mops(t):
    s = BeautifulSoup(t, "html.parser"); best = max(s.find_all("table"), key=lambda x: len(x.find_all("tr")), default=None)
    if best is None or "公司代號" not in best.get_text():
        if "查無" in t or "無符合" in t: return []
        raise Unexpected("沒有表格：" + " ".join(s.get_text(" ").split())[:150])
    return grid(best)

def js(t):
    d = kline._json(t); s = str(d.get("stat") or "")
    if s and s.lower() != "ok":
        if "沒有符合" in s or "無相關資料" in s or "查無" in s: return []
        raise Unexpected("stat " + s[:60])
    x = [y for y in (d.get("tables") or [d]) if y.get("data")]
    return [[y.get("fields")] + y["data"] for y in x]

def main():
    c = C(tries=4, backoff=10); jobs = []; which = sys.argv[1]; end = 60 * float(sys.argv[2])
    if which == "mops":
        for y in range(2026, 2003, -1):
            for k in ("sii", "otc", "rotc"): jobs.append((f"mops-{k}-{y}", MOPS, mops, {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "TYPEK": k, "year": str(y - 1911), "month": "", "b_date": "", "e_date": "", "type": ""}))
    if which == "tpex":
        for y in range(2026, 2006, -1):
            jobs.append((f"tpexred-{y}", f"{O}bulletin/revivt?startDate={y}/01/01&endDate={y}/12/31&response=json", js, None))
            jobs.append((f"tpexex-{y}", f"{O}bulletin/exDailyQ?startDate={y}/01/01&endDate={y}/12/31&response=json", js, None))
    if which == "twse":
        for y in range(2026, 2003, -1): jobs.append((f"twsered-{y}", f"{T}reducation/TWTAUU?startDate={y}0101&endDate={y}1231&response=json", js, None))
        for y in range(2026, 2003, -1):
            for a, b in (("0101", "0531"), ("0601", "0630"), ("0701", "0715"), ("0716", "0731"), ("0801", "0815"), ("0816", "0831"), ("0901", "1231")):
                jobs.append((f"twseex-{y}-{a}", f"{T}exRight/TWT49U?startDate={y}{a}&endDate={y}{b}&response=json", js, None))
    fails = 0
    def run(name, url, parse, form):
        nonlocal fails
        p = RAW / f"{name}.json.gz"
        if p.exists(): return json.loads(gzip.decompress(p.read_bytes()))
        if time.time() - t0 > end or fails >= 8: return None
        c.form = form
        try: d = c.get(url, parse)
        except (Blocked, Unexpected) as e: log(f"{name} 失敗 {e}"); fails += 1; return None
        fails = 0; p.write_bytes(gzip.compress(json.dumps(d, ensure_ascii=False).encode())); log(f"{name} {len(d)} {sum(len(x) for x in d)}"); return d
    got = {j[0]: run(*j) for j in jobs}
    if which == "twse":   # 減資明細：每仟股換發幾股、每股退還多少
        for n, d in got.items():
            if not n.startswith("twsered"): continue
            for tb in d or []:
                for r in tb[1:]:
                    code, fd = [x.strip() for x in str(r[10]).split(",")[:2]]
                    if len(code) == 4: run(f"twsereddet-{code}-{fd}", f"{T}reducation/TWTAVUDetail?STK_NO={code}&FILE_DATE={fd}&response=json", lambda t: kline._json(t), None)
    log(f"{c.requests} 次請求")

main()
