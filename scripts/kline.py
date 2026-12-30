"""個股詳細頁 K 線圖的日線資料：開高低收與成交量，三市場，從官方查得到的最早一天到最新交易日。

來源（都是官方的「全市場單日」報表，一次請求一天，不逐檔查）
    上市  www.twse.com.tw  MI_INDEX（每日收盤行情）            2004-02-11 起
    上櫃  www.tpex.org.tw  afterTrading/otc（上櫃股票行情）    2007-07-02 起
          www.tpex.org.tw  afterTrading/tradingStock（個股日成交資訊，逐檔逐月）補更早的月份
    興櫃  www.tpex.org.tw  EMdes010（興櫃股票日行情表 CSV）    2007-01-02 起
          www.tpex.org.tw  emerging/historical（興櫃個股歷史行情，逐檔逐月）用在先補少數個股
    興櫃是議價交易，沒有開盤價和收盤價：以前一日均價當開、當日均價當收（與站上其他地方的
    興櫃股價同口徑），高低為當日最高、最低成交價。
    價格一律未還原權息；沒有成交的日子不列。面額變更（例如 1 股換 10 股）另記在 index.json 的
    splits，前端把變更前的價格與成交量換算成新股再畫。

輸出 docs/data/kline/（前端 docs/assets/kline.js 讀取；價格是整數，元 × 100；量是張）
    index.json          {asOf, years, ver, noBase, done, splits, only, pending}
                         only：只先開放這幾檔時才有，前端不顯示其他個股的 K 線，每日更新也只更新這幾檔
                         pending：更早的價格還沒補完的代號，前端加一句說明
    d/<代號>.json        今年以前的全部日線，差值壓縮；只有補歷史時才寫，每日更新不動它
    y/<年>/<前兩碼>.json  {dates, s: {代號: [[日期索引, 市場, 開, 高, 低, 收, 量], ...]}}
                         每日更新只改寫當年這一層（約 90 個小檔），repo 不會每天長大一份全史

用法
    python kline.py daily                          每日更新：補最近幾天還沒定案的行情
    python kline.py fetch --group twse|tpex|old    補歷史：把查到的行情存進 kline_raw/，可中斷續跑
    python kline.py fetch --group stock --codes 6696,6945    只補這幾檔：興櫃與上櫃期間逐檔逐月查
    python kline.py build [--codes 6696,6945]      把 kline_raw/ 整理成 docs/data/kline/

抓取用 Scrapling 的一般 HTTP 請求（不模擬瀏覽器指紋、不用任何繞過防護的功能），
一次一個請求、固定間隔；被限流就停下來等，連續失敗就收工。
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from util import DATA_DIR, ROOT, UA, log, now_taipei, num, read_json, write_json

OUT = DATA_DIR / "kline"
RAW = ROOT / "kline_raw"
MARKETS = {"l": "上市", "o": "上櫃", "e": "興櫃"}
START = {"l": date(2004, 2, 11), "o": date(2007, 6, 16), "e": date(2007, 1, 1)}
OTC_FROM = date(2007, 7, 2)  # 上櫃整批行情從這天起有資料（實測），可用來判斷休市
OLDEST = "1994-01"           # 逐檔查上櫃舊行情的下限
DELAY = {"www.twse.com.tw": 6.0, "www.tpex.org.tw": 2.0}
MAX_DELAY = 15           # 被限流一次就把間隔加長，最多到這麼多秒
LOOKBACK = 10            # 每日更新往回檢查幾個日曆日
FINAL_HOUR = 18          # 當天這個時間以後查到的行情才算定案，之前的下一輪會再查一次

# 面額變更後換發新股：{代號: [(新股開始買賣日, 1 股舊股換幾股)]}
# 上市、上櫃取自證交所 TWTB8U、櫃買中心 pvChgRslt（2014 年開放面額變更起到 2026-12-26 的全部），
# 倍數＝停止買賣前收盤 ÷ 恢復買賣參考價；之後的由每日更新自己查這兩份名單補上（official_splits）。
# 興櫃沒有名單，由停牌前後的價格找出、再對櫃買中心「彈性面額股票專區」的變更日期與公司公告，
# 興櫃第一家辦理的是 6919（2024-03-29），之後新增的要人工加。
SPLITS = {
    "2245": [("2025-09-08", 2)],    # 興櫃
    "2327": [("2025-08-25", 4)],
    "3086": [("2026-04-20", 10)],
    "3093": [("2022-12-12", 4)],
    "4747": [("2026-08-31", 2)],
    "4763": [("2025-06-30", 10)],
    "5278": [("2024-12-09", 10)],
    "5314": [("2025-03-31", 20)],
    "5536": [("2022-09-19", 2)],
    "5904": [("2026-08-10", 10)],
    "6415": [("2022-07-13", 4)],
    "6531": [("2021-10-18", 2)],
    "6548": [("2019-09-09", 10), ("2022-09-05", 2.5)],
    "6613": [("2022-08-29", 2)],
    "6696": [("2026-08-31", 10)],   # 興櫃：8/20～8/28 停止買賣
    "6763": [("2024-09-09", 10)],
    "6870": [("2026-12-28", 4)],
    "6919": [("2024-03-29", 2), ("2025-07-21", 10)],   # 前一次在興櫃
    "6949": [("2026-09-07", 20)],
    "7731": [("2024-07-22", 2)],    # 興櫃
    "7780": [("2026-01-19", 10)],
    "8070": [("2020-08-17", 10)],
    "8422": [("2025-11-17", 10)],
    "8476": [("2024-11-11", 2)],
    "8932": [("2024-09-09", 2), ("2026-03-09", 2)],
    "8937": [("2026-04-13", 4)],
}

URLS = {
    "l": "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=ALLBUT0999&response=json",
    "o": "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={d:%Y/%m/%d}&type=EW&response=json",
    "e": "https://www.tpex.org.tw/www/zh-tw/emerging/dailyDl?name=EMdes010.{d:%Y%m%d}-C.csv",
    "stock": "https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code={code}&date={d:%Y/%m/%d}&response=json",
    "splits_l": "https://www.twse.com.tw/rwd/zh/change/TWTB8U?startDate={a:%Y%m%d}&endDate={b:%Y%m%d}&response=json",
    "splits_o": "https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt?startDate={a:%Y/%m/%d}&endDate={b:%Y/%m/%d}&response=json",
    "esb": "https://www.tpex.org.tw/www/zh-tw/emerging/historical?code={code}&date={d:%Y/%m/%d}&response=json",
}
BLOCK_MARKERS = ("因為安全性考量", "captcha", "驗證碼", "access denied", "too many requests", "請求過於頻繁")


class Blocked(RuntimeError):
    """站台限流或要求驗證。"""


class Unexpected(RuntimeError):
    """暫時性錯誤或看不懂的回應。"""


# ---------------------------------------------------------------- 解析

def cents(v) -> int | None:
    x = num(v)
    return round(x * 100) if x is not None and x > 0 else None


def row_of(o, h, l, c, shares) -> list[int] | None:
    """[開, 高, 低, 收, 張]；任何一個價格缺（當天沒成交）就回 None。"""
    p = [cents(x) for x in (o, h, l, c)]
    if None in p:
        return None
    return p + [round((num(shares) or 0) / 1000)]


def is_stock(code: str) -> bool:
    return len(code) == 4 and code.isdigit()


def _index(fields: list, wanted: dict[str, str]) -> dict[str, int]:
    names = [re.sub(r"\s", "", str(f)) for f in fields]
    return {k: names.index(v) for k, v in wanted.items()}


def parse_listed(text: str, day: date) -> dict | None:
    """MI_INDEX → {代號: [名稱, 列或 None]}；休市回 None。"""
    d = _json(text)
    if d.get("stat") != "OK":
        if "沒有符合" in str(d.get("stat")):
            return None
        raise Unexpected(f"MI_INDEX {day}：{d.get('stat')}")
    if d.get("date") != f"{day:%Y%m%d}":
        raise Unexpected(f"MI_INDEX 日期不符：要 {day}，回 {d.get('date')}")
    tables = [t for t in d.get("tables", []) if "開盤價" in (t.get("fields") or [])]
    if not tables:
        return None
    t = tables[-1]
    ix = _index(t["fields"], {"c": "證券代號", "n": "證券名稱", "v": "成交股數",
                              "o": "開盤價", "h": "最高價", "l": "最低價", "p": "收盤價"})
    return _rows(t["data"], ix)


def parse_otc(text: str, day: date) -> dict | None:
    d = _json(text)
    if d.get("date") != f"{day:%Y%m%d}":
        raise Unexpected(f"上櫃行情日期不符：要 {day}，回 {d.get('date')}")
    out: dict = {}
    for t in d.get("tables", []):
        if not t.get("data") or "代號" not in [str(f).strip() for f in t.get("fields") or []]:
            continue
        ix = _index(t["fields"], {"c": "代號", "n": "名稱", "v": "成交股數",
                                  "o": "開盤", "h": "最高", "l": "最低", "p": "收盤"})
        out.update(_rows(t["data"], ix))
    return out or None


def _rows(data: list, ix: dict[str, int]) -> dict:
    out = {}
    for r in data:
        code = str(r[ix["c"]]).strip()
        if is_stock(code):
            out[code] = [str(r[ix["n"]]).strip(),
                         row_of(r[ix["o"]], r[ix["h"]], r[ix["l"]], r[ix["p"]], r[ix["v"]])]
    return out


def parse_esb(text: str, day: date) -> dict | None:
    """EMdes010 CSV；檔案不存在（站台回 404 頁面）時回 None。"""
    if not text.startswith("TITLE"):
        if "404" in text[:300]:
            return None
        raise Unexpected(f"興櫃行情 {day}：看不懂的回應 {text[:60]!r}")
    out: dict = {}
    ix = None
    seen = None
    for r in csv.reader(io.StringIO(text)):
        if r and r[0] == "DATADATE":
            m = re.search(r"(\d+)年(\d+)月(\d+)日", r[1])
            seen = date(int(m[1]) + 1911, int(m[2]), int(m[3])) if m else None
        elif r and r[0] == "HEADER":
            ix = _index(r, {"c": "證券代號", "avg": "日均價", "prev": "前日均價",
                            "h": "最高", "l": "最低", "v": "成交量"})
        elif r and r[0] == "BODY" and ix:
            code = r[ix["c"]].strip()
            if is_stock(code):
                avg, prev = r[ix["avg"]], r[ix["prev"]]
                # 登錄首日沒有前一日均價，以當日均價當開
                out[code] = [r[ix["c"] + 1].strip(),
                             row_of(prev if cents(prev) else avg, r[ix["h"]], r[ix["l"]], avg, r[ix["v"]])]
    if seen != day:
        raise Unexpected(f"興櫃行情日期不符：要 {day}，回 {seen}")
    return out or None


def parse_stock_month(text: str, code: str) -> dict[str, list[int]]:
    """個股日成交資訊（逐檔逐月）→ {日期: 列}；該月不在上櫃時回空的。"""
    d = _json(text)
    out: dict[str, list[int]] = {}
    for t in d.get("tables", []):
        rows = t.get("data") or []
        if not rows:
            continue
        if str(d.get("code") or "").strip() != code:
            raise Unexpected(f"個股日成交資訊代號不符：要 {code}，回 {d.get('code')}")
        names = [re.sub(r"\s", "", str(f)) for f in t["fields"]]
        vol = next(i for i, n in enumerate(names) if n in ("成交仟股", "成交張數"))
        ix = _index(t["fields"], {"d": "日期", "o": "開盤", "h": "最高", "l": "最低", "p": "收盤"})
        for r in rows:
            m = re.match(r"\s*(\d+)/(\d+)/(\d+)", str(r[ix["d"]]))
            row = row_of(r[ix["o"]], r[ix["h"]], r[ix["l"]], r[ix["p"]], (num(r[vol]) or 0) * 1000)
            if m and row:
                out[date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()] = row
    return out


def parse_esb_month(text: str, code: str) -> dict[str, list[int]]:
    """興櫃個股歷史行情（逐檔逐月）→ {日期: [均價, 高, 低, 均價, 張]}；該月不在興櫃時回空的。

    欄位有兩組，前一組是電腦議價點選成交（與全市場日行情表同口徑），後一組是大額議價，不用。
    這張表沒有前一日均價，開盤價由 esb_opens 補。
    """
    d = _json(text)
    if d.get("stat") != "ok" and "查無" not in str(d.get("stat")):
        raise Unexpected(f"興櫃個股歷史行情 {code}：{d.get('stat')}")
    out: dict[str, list[int]] = {}
    for t in d.get("tables", []):
        rows = t.get("data") or []
        if not rows:
            continue
        names = [re.sub(r"\s", "", str(f)) for f in t["fields"]]
        ix = {k: names.index(v) for k, v in {"d": "日期", "v": "成交股數", "h": "成交最高",
                                             "l": "成交最低", "a": "成交均價"}.items()}
        for r in rows:
            m = re.match(r"\s*(\d+)/(\d+)/(\d+)", str(r[ix["d"]]))
            row = row_of(r[ix["a"]], r[ix["h"]], r[ix["l"]], r[ix["a"]], r[ix["v"]])
            if m and row:
                out[date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()] = row
    return out


def parse_splits(text: str) -> dict[str, list]:
    """證交所、櫃買的面額變更恢復買賣名單 → {代號: [[新股開始買賣日, 1 股換幾股]]}。"""
    d = _json(text)
    out: dict[str, list] = {}
    for t in d.get("tables") or [d]:
        for r in t.get("data") or []:
            m = re.fullmatch(r"(\d{2,3})/?(\d\d)/?(\d\d)", str(r[0]).strip())
            code, before, ref = str(r[1]).strip(), num(r[3]), num(r[4])
            if not (m and is_stock(code) and before and ref):
                continue
            n = round(before / ref * 2) / 2      # 參考價四捨五入到分，倍數取最近的 0.5
            if n <= 1 or abs(before / ref / n - 1) > 0.02:
                log(f"  {code} 面額變更的倍數看不懂：{before} → {ref}")
                continue
            iso = date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()
            out.setdefault(code, []).append([iso, int(n) if n == int(n) else n])
    return out


def merge_splits(*sources: dict) -> dict[str, list]:
    """合併多份 {代號: [(日期, 倍數)]}；同一檔同一天以先出現的為準，依日期排序。"""
    out: dict[str, dict] = {}
    for src in sources:
        for code, items in src.items():
            for iso, n in items:
                out.setdefault(code, {}).setdefault(iso, n)
    return {c: [[d, x[d]] for d in sorted(x)] for c, x in sorted(out.items())}


def esb_opens(rows: dict[str, list[int]]) -> dict[str, list[int]]:
    """興櫃逐檔行情補上開盤價＝前一個成交日的均價；登錄首日沒有前一日，維持當日均價。"""
    out, prev = {}, None
    for d in sorted(rows):
        o, h, l, c, v = rows[d]
        out[d] = [prev or o, h, l, c, v]
        prev = c
    return out


def split_opens(splits: list, series: dict[str, tuple[str, list[int]]]) -> None:
    """興櫃的「前一日均價」在面額變更後第一天還是舊股的價，換算成新股。"""
    for start, n in splits:
        days = sorted(series)
        i = next((i for i, d in enumerate(days) if d >= start), None)
        if i and series[days[i]][0] == "e":
            m, (_, h, l, c, v) = series[days[i]]
            series[days[i]] = (m, [round(series[days[i - 1]][1][3] / n), h, l, c, v])


def _json(text: str) -> dict:
    try:
        d = json.loads(text)
    except ValueError as exc:
        raise Unexpected(f"不是 JSON：{text[:60]!r}") from exc
    if not isinstance(d, dict):
        raise Unexpected("JSON 不是物件")
    return d


PARSERS = {"l": parse_listed, "o": parse_otc, "e": parse_esb}


# ---------------------------------------------------------------- 抓取

class Client:
    def __init__(self, tries: int = 5, backoff: float = 15):
        from scrapling.fetchers import FetcherSession  # build 與測試不必安裝

        self._fs = FetcherSession(
            impersonate=None, stealthy_headers=False,
            headers={"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9"},
            timeout=45, retries=1,
        )
        self.s = self._fs.__enter__()
        self.tries, self.backoff = tries, backoff
        self.requests = 0
        self._last: dict[str, float] = {}

    def close(self) -> None:
        self._fs.__exit__(None, None, None)

    def text(self, url: str) -> str:
        host = url.split("/")[2]
        gap = DELAY[host] - (time.monotonic() - self._last.get(host, -1e9))
        if gap > 0:
            time.sleep(gap)
        self._last[host] = time.monotonic()
        self.requests += 1
        try:
            r = self.s.get(url)
        except Exception as exc:  # noqa: BLE001  連線層錯誤型別依底層套件而異
            raise Unexpected(f"連線失敗：{exc!r:.120}") from exc
        body = r.body if isinstance(r.body, bytes) else str(r.body).encode()
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = body.decode("cp950", "replace")
        low = text[:3000].lower()
        if r.status in (307, 403, 429) or any(m in low for m in BLOCK_MARKERS):
            # 證交所限流時回 307；之後放慢，不換方法硬試
            DELAY[host] = min(MAX_DELAY, DELAY[host] * 1.25)
            raise Blocked(f"HTTP {r.status} {url}")
        if r.status != 200:
            raise Unexpected(f"HTTP {r.status} {url}")
        return text

    def get(self, url: str, parse):
        """抓一次並解析；暫時性錯誤退避重試，限流則等更久。"""
        last: Exception | None = None
        for i in range(self.tries):
            if i:
                time.sleep(self.backoff * 2 ** (i - 1) * (4 if isinstance(last, Blocked) else 1))
            try:
                return parse(self.text(url))
            except (Blocked, Unexpected) as exc:
                last = exc
                log(f"  第 {i + 1} 次：{exc}")
        raise last  # type: ignore[misc]

    def day(self, market: str, d: date) -> dict | None:
        return self.get(URLS[market].format(d=d), lambda t: PARSERS[market](t, d))

    def month(self, code: str, d: date) -> dict[str, list[int]]:
        return self.get(URLS["stock"].format(code=code, d=d), lambda t: parse_stock_month(t, code))

    def esb_month(self, code: str, d: date) -> dict[str, list[int]]:
        return self.get(URLS["esb"].format(code=code, d=d), lambda t: parse_esb_month(t, code))


# ---------------------------------------------------------------- 補歷史：原始檔

class RawYears:
    """kline_raw/<市場>/<年>.json.gz：{日期: {代號: [名稱, 列或 null]}}；查過但沒行情的日子是 {}。"""

    def __init__(self, market: str):
        self.dir = RAW / market
        self.years: dict[int, dict] = {}
        self.dirty: set[int] = set()

    def year(self, y: int) -> dict:
        if y not in self.years:
            p = self.dir / f"{y}.json.gz"
            self.years[y] = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        return self.years[y]

    def has(self, d: date) -> bool:
        return d.isoformat() in self.year(d.year)

    def put(self, d: date, rows: dict | None) -> None:
        self.year(d.year)[d.isoformat()] = rows or {}
        self.dirty.add(d.year)

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for y in sorted(self.dirty):
            blob = json.dumps(dict(sorted(self.years[y].items())), ensure_ascii=False, separators=(",", ":"))
            tmp = self.dir / f"{y}.tmp"
            tmp.write_bytes(gzip.compress(blob.encode(), 6))
            tmp.replace(self.dir / f"{y}.json.gz")
        self.dirty.clear()


def weekdays(start: date, end: date) -> list[date]:
    """由新到舊的週一到週五，另含歷年補行交易的週六。"""
    n = (end - start).days
    days = (end - timedelta(days=i) for i in range(n + 1))
    return [d for d in days if d.weekday() < 5 or (d.weekday() == 5 and d.year <= 2019)]


def fetch_days(c: Client, market: str, since: date, end: date, deadline: float) -> bool:
    """回傳是否全部查完。興櫃跳過上櫃已查出休市的日子，少打沒有檔案的網址。"""
    raw = RawYears(market)
    days = [d for d in weekdays(max(since, START[market]), end) if not raw.has(d)]
    if market == "e":
        otc = RawYears("o")
        closed = lambda d: d >= OTC_FROM and otc.year(d.year).get(d.isoformat()) == {}  # noqa: E731
        days = [d for d in days if not closed(d)]
    log(f"{MARKETS[market]}：還有 {len(days)} 天要查")
    fails = done = 0
    try:
        for d in days:
            if time.monotonic() > deadline:
                log("時間到，先收工")
                return False
            try:
                raw.put(d, c.day(market, d))
                fails = 0
                done += 1
            except (Blocked, Unexpected) as exc:
                fails += 1
                log(f"  {MARKETS[market]} {d} 放棄：{exc}")
                if fails >= 3:
                    log("連續三天失敗，先收工")
                    return False
            if done % 100 == 0:
                raw.save()
                log(f"  {MARKETS[market]} 到 {d}，本次 {done} 天")
    finally:
        raw.save()
    return True


def first_days(codes: set[str]) -> dict[str, tuple[str, str]]:
    """整批行情裡每檔最早有成交的（日期, 市場）。"""
    first: dict[str, tuple[str, str]] = {}
    for m in MARKETS:
        for p in sorted((RAW / m).glob("*.json.gz")):
            if int(p.name[:4]) > 2008:
                break
            for d, rows in json.loads(gzip.decompress(p.read_bytes())).items():
                for code, (_, row) in rows.items():
                    if row and code in codes and (code not in first or d < first[code][0]):
                        first[code] = (d, m)
    return first


# 往前查會漏掉的上櫃個股：{代號: (從哪個月往前, 官方掛牌月)}，一路查到掛牌月，中間沒資料也不停。
# 前五檔停牌超過四個月（6130 停牌期間亞全改名基因，掛牌日相同），後七檔 2007 年上半年由興櫃轉上櫃、
# 開頭是興櫃所以不在 old_targets 裡。2026-12-28 用櫃買中心公司基本資料的上櫃日期逐檔核對過；
# 6190、4111、6122 掛牌日也較早，但官方在 2002 年以前查不到（只有孤立的 1999-05-07 一天），不補。
SINCE = {
    "5321": ("2007-03", "1996-12"), "6130": ("2011-12", "2002-03"), "4413": ("2006-11", "1999-07"),
    "5302": ("1995-10", "1994-01"), "5011": ("2003-11", "1999-05"),
    "3402": ("2007-07", "2007-01"), "3206": ("2007-07", "2007-01"), "3294": ("2007-07", "2007-04"),
    "8040": ("2007-07", "2007-04"), "3303": ("2007-07", "2007-05"), "8234": ("2007-07", "2007-06"),
    "1582": ("2007-07", "2007-01"),
}


def old_targets(first: dict[str, tuple[str, str]]) -> dict[str, str]:
    """整批行情起點之前可能已在上櫃的個股 → 要往前查的第一個月份。

    上櫃：整批行情一開始就有的。上市：在上市整批行情起點之後才出現的（可能是上櫃轉來）；
    起點當天就在上市的不查，前面隔著一段查不到的上市期間，接不起來。
    """
    out = {}
    for code, (d, m) in first.items():
        if (m == "o" and d < "2007-08-15") or (m == "l" and "2004-02-20" < d < "2007-08-15"):
            out[code] = d[:7]
    return out | {c: a for c, (a, _) in SINCE.items() if c in first}


def prev_month(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:])
    return f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"


def walk_back(month, code: str, path: Path, start: str, deadline: float, since: str = "9999") -> bool:
    """用 month(代號, 日) 逐月往前查到連續四個月沒資料為止，但至少查到 since；每查 24 個月存一次。回傳這檔是否查完。"""
    doc = read_json(path, None) or {"next": start, "empty": 0, "rows": {}}
    n = 0
    while doc["next"]:
        if time.monotonic() > deadline:
            write_json(path, doc)
            return False
        got = month(code, date.fromisoformat(doc["next"] + "-01"))
        doc["rows"].update(got)
        doc["empty"] = 0 if got else doc["empty"] + 1
        ym = prev_month(doc["next"])
        doc["next"] = None if (doc["empty"] >= 4 and ym < since) or ym < OLDEST else ym
        n += 1
        if n % 24 == 0:
            write_json(path, doc)
    write_json(path, doc)
    return True


def fetch_old(c: Client, deadline: float) -> bool:
    out = RAW / "old"
    targets = old_targets(first_days(site_codes()))
    todo = [x for x in sorted(targets) if (read_json(out / f"{x}.json", None) or {"next": 1})["next"]]
    log(f"上櫃舊行情：{len(targets)} 檔要往前查，還有 {len(todo)} 檔")
    fails = 0
    for i, code in enumerate(todo, 1):
        try:
            if not walk_back(c.month, code, out / f"{code}.json", targets[code], deadline, SINCE.get(code, ("", "9999"))[1]):
                log("時間到，先收工")
                return False
            fails = 0
        except (Blocked, Unexpected) as exc:
            fails += 1
            log(f"  {code} 放棄：{exc}")
            if fails >= 3:
                log("連續三檔失敗，先收工")
                return False
        if i % 20 == 0:
            log(f"  {i}/{len(todo)} 檔，{c.requests} 次請求")
    return fails == 0


def fetch_stocks(c: Client, codes: list[str], end: date, deadline: float) -> bool:
    """少數個股從最近一個月逐月往前查：先上櫃、再興櫃（轉板當月兩邊都有）。不含上市期間。"""
    for code in codes:
        old, esb = RAW / "old" / f"{code}.json", RAW / "em" / f"{code}.json"
        if not walk_back(c.month, code, old, f"{end:%Y-%m}", deadline):
            return False
        first = min((read_json(old, {}) or {}).get("rows") or [end.isoformat()])
        if not walk_back(c.esb_month, code, esb, first[:7], deadline):
            return False
        log(f"  {code}：上櫃 {len(read_json(old, {})['rows'])} 天、興櫃 {len(read_json(esb, {})['rows'])} 天")
    return True


def pick(codes: str) -> list[str]:
    out = [x for x in re.split(r"[,\s]+", codes) if x]
    bad = [x for x in out if not is_stock(x)]
    if bad:
        raise SystemExit(f"代號不對：{bad}")
    return out


def cmd_fetch(args) -> int:
    since = date.fromisoformat(args.since) if args.since else date.min
    end = date.fromisoformat(args.end) if args.end else now_taipei().date() - timedelta(days=1)
    deadline = time.monotonic() + args.max_minutes * 60
    c = Client()
    try:
        if args.group == "old":
            ok = fetch_old(c, deadline)
        elif args.group == "stock":
            ok = fetch_stocks(c, pick(args.codes), end, deadline)
        else:
            ok = all([fetch_days(c, m, since, end, deadline) for m in {"twse": "l", "tpex": "oe"}[args.group]])
    finally:
        c.close()
    log(f"{'全部查完' if ok else '尚未查完'}，共 {c.requests} 次請求")
    return 0


# ---------------------------------------------------------------- 輸出格式

def encode_base(code: str, rows: list[tuple[str, str, list[int]]]) -> dict:
    """[(日期, 市場, [開, 高, 低, 收, 張]), ...] 由舊到新 → 差值壓縮。"""
    doc: dict = {"c": code, "m": [], "t": [], "o": [], "h": [], "l": [], "k": [], "v": []}
    prev_day, prev, market = date(1970, 1, 1), 0, None
    for iso, m, (o, h, l, c, v) in rows:
        d = date.fromisoformat(iso)
        if m != market:
            doc["m"].append([iso, m])
            market = m
        doc["t"].append((d - prev_day).days)
        doc["o"].append(o - prev)
        doc["h"].append(h - max(o, c))
        doc["l"].append(min(o, c) - l)
        doc["k"].append(c - prev)
        doc["v"].append(v)
        prev_day, prev = d, c
    doc["c"] = doc.pop("k")
    return doc


def decode_base(doc: dict) -> list[tuple[str, str, list[int]]]:
    out = []
    d, prev, marks, seg = date(1970, 1, 1), 0, doc["m"], -1
    for i, gap in enumerate(doc["t"]):
        d += timedelta(days=gap)
        iso = d.isoformat()
        while seg + 1 < len(marks) and marks[seg + 1][0] <= iso:
            seg += 1
        o, c = prev + doc["o"][i], prev + doc["c"][i]
        out.append((iso, marks[seg][1], [o, max(o, c) + doc["h"][i], min(o, c) - doc["l"][i], c, doc["v"][i]]))
        prev = c
    return out


Year = dict[str, dict[str, tuple[str, list[int]]]]   # {代號: {日期: (市場, 列)}}


def read_year(year: str, out: Path = OUT) -> Year:
    data: Year = {}
    for p in sorted((out / "y" / year).glob("??.json")):
        # 壞檔直接報錯：當成空的會讓當年行情被靜默清掉
        doc = json.loads(p.read_text(encoding="utf-8"))
        for code, rows in doc["s"].items():
            data[code] = {doc["dates"][r[0]]: (r[1], r[2:]) for r in rows}
    return data


def write_year(year: str, data: Year, out: Path = OUT) -> dict[str, str]:
    """回傳 {'年/前兩碼': 內容雜湊}；內容沒變的檔案不改寫。一檔一行，git 只需存差異。"""
    shards: dict[str, dict] = {}
    for code in sorted(data):
        if data[code]:
            shards.setdefault(code[:2], {})[code] = data[code]
    ver = {}
    for key, stocks in shards.items():
        dates = sorted({d for days in stocks.values() for d in days})
        at = {d: i for i, d in enumerate(dates)}
        dump = lambda x: json.dumps(x, separators=(",", ":"))  # noqa: E731
        lines = ",\n".join(f'"{c}":' + dump([[at[d], days[d][0], *days[d][1]] for d in sorted(days)])
                           for c, days in stocks.items())
        text = f'{{"dates":{dump(dates)},"s":{{\n{lines}\n}}}}\n'
        path = out / "y" / year / f"{key}.json"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        ver[f"{year}/{key}"] = hashlib.sha1(text.encode()).hexdigest()[:8]
    return ver


def site_codes() -> set[str]:
    return {r["c"] for r in read_json(DATA_DIR / "latest.json", []) or []}


def write_index(idx: dict, codes: set[str], splits: dict[str, list], out: Path = OUT) -> None:
    idx["years"] = sorted({k.split("/")[0] for k in idx["ver"] if "/" in k})
    have = {p.stem for p in (out / "d").glob("*.json")}
    idx["noBase"] = sorted(codes - have)
    # 還沒開始買賣的先不列：新股第一天的行情進來以後才換算
    began = {c: [x for x in splits[c] if x[0] <= idx["asOf"]] for c in sorted(splits) if c in codes}
    idx["splits"] = {c: x for c, x in began.items() if x}
    write_json(out / "index.json", idx)


# ---------------------------------------------------------------- 整理成網站資料

RENAMED = {("絡達", "達發"), ("亞全", "基因")}   # 前兩個字不同但查證過是同一家改名的


def same_company(a: str, b: str) -> bool:
    """簡稱前兩個字相同就當同一家（巨有→巨有科技、倚天→倚天酷碁-創）。"""
    return a[:2] == b[:2] or (a[:2], b[:2]) in RENAMED


def drop_reused(rows: list, names: dict[str, str], code: str = "") -> list:
    """代號被別家公司重複使用時，只留現在這家：中斷超過一年且名稱不同，前段丟掉。"""
    for i in range(len(rows) - 1, 0, -1):
        a, b = rows[i - 1][0], rows[i][0]
        if (date.fromisoformat(b) - date.fromisoformat(a)).days > 365 and names.get(a) and names.get(b):
            same = same_company(names[a], names[b])
            log(f"  {code} 中斷 {a} {names[a]} → {b} {names[b]}：{'同一家，保留' if same else '別家公司用過，捨棄前段'}")
            if not same:
                return rows[i:]
    return rows


def gap_start(rows: dict[str, tuple[str, list[int]]], partial: dict[str, str]) -> str | None:
    """某市場只補到一半、而這檔一開始就在裡面時，回傳可以接續的第一天。

    更早在別的市場的行情先不放，免得中間缺一大段看起來像停牌。
    """
    cuts = []
    for m, since in partial.items():
        first = min((d for d, x in rows.items() if x[0] == m), default=None)
        if first and (date.fromisoformat(first) - date.fromisoformat(since)).days <= 31:
            cuts.append(first)
    return max(cuts, default=None)


def earlier_missing(rows: dict[str, tuple[str, list[int]]], partial: dict[str, str]) -> bool:
    """興櫃還沒補完時，一開始就在上市或上櫃的個股，前面多半還有興櫃的行情沒放進來。"""
    return "e" in partial and bool(rows) and rows[min(rows)][0] != "e"


def cmd_build(args) -> int:
    only = sorted(pick(args.codes))
    codes = set(only) or site_codes()
    series: dict[str, dict[str, tuple[str, list[int]]]] = {c: {} for c in codes}
    names: dict[str, dict[str, str]] = {c: {} for c in codes}
    calendar: dict[str, set[str]] = {m: set() for m in MARKETS}
    asked: dict[str, str] = {}   # 各市場查到哪一天
    complete: set[str] = set()   # 已逐檔補完的個股
    clash = 0
    old = RAW / "old"
    for p in sorted(old.glob("*.json")) if old.exists() else []:
        if p.stem in series:
            for d, row in json.loads(p.read_text())["rows"].items():
                series[p.stem][d] = ("o", row)
    for p in sorted((RAW / "em").glob("*.json")):
        if p.stem in series:
            complete.add(p.stem)
            for d, row in esb_opens(json.loads(p.read_text())["rows"]).items():
                series[p.stem].setdefault(d, ("e", row))
    for m in "eol":   # 同一天兩個市場都有時（轉板日），以較高的板為準
        for p in sorted((RAW / m).glob("*.json.gz")):
            for d, rows in json.loads(gzip.decompress(p.read_bytes())).items():
                asked[m] = min(asked.get(m, d), d)
                if rows:
                    calendar[m].add(d)
                for code, (name, row) in rows.items():
                    if code in series and row:
                        clash += d in series[code] and series[code][d][0] != m
                        series[code][d] = (m, row)
                        names[code][d] = name
    partial = {m: d for m, d in asked.items() if d > (START[m] + timedelta(days=7)).isoformat()}
    pending = []
    this_year = str(now_taipei().year)
    years: dict[str, Year] = {}
    base_dir = OUT / "d"
    base_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1()
    total = 0
    for code in sorted(codes):
        cut = None if code in complete else gap_start(series[code], partial)
        if cut or (code not in complete and earlier_missing(series[code], partial)):
            pending.append(code)
        if cut:
            series[code] = {d: x for d, x in series[code].items() if d >= cut}
        split_opens(SPLITS.get(code, []), series[code])
        rows = [(d, *series[code][d]) for d in sorted(series[code])]
        kept = drop_reused(rows, names[code], code)
        base = [r for r in kept if r[0][:4] < this_year]
        recent = [r for r in kept if r[0][:4] >= this_year]
        total += len(kept)
        path = base_dir / f"{code}.json"
        if base:
            write_json(path, encode_base(code, base))
            digest.update(path.read_bytes())
        for d, m, row in recent:
            years.setdefault(d[:4], {}).setdefault(code, {})[d] = (m, row)
    ver = {"d": digest.hexdigest()[:8]}
    for y, data in years.items():
        ver.update(write_year(y, data))
    last = {m: max(calendar[m], default="") for m in MARKETS}
    done = {}
    for d in sorted(calendar["l"])[-LOOKBACK:]:
        done[d] = "".join(m for m in MARKETS if d in calendar[m])
    idx = {"asOf": last["l"] or max(max(s) for s in series.values() if s), "years": [], "ver": ver, "noBase": [], "done": done}
    if only:
        idx["only"] = only
    if pending:
        idx["pending"] = pending
        log("還沒補完：" + "、".join(f"{MARKETS[m]}只到 {d}" for m, d in partial.items()) + f"，影響 {len(pending)} 檔")
    write_index(idx, codes, merge_splits(SPLITS))
    log(f"完成：{sum(bool(s) for s in series.values())}/{len(codes)} 檔、{total} 筆；轉板日重疊 {clash} 筆；"
        + "、".join(f"{MARKETS[m]} {min(calendar[m], default='—')}～{last[m] or '—'} {len(calendar[m])} 天" for m in MARKETS))
    return 0


# ---------------------------------------------------------------- 每日更新

def update_days(idx: dict, data: dict[str, Year], codes: set[str], now: datetime, fetch) -> int:
    """把還沒定案的日子查一次並寫進 data；回傳有新行情的（日、市場）組數。fetch(市場, 日) 同 Client.day。"""
    done, changed = idx["done"], 0
    today = now.date()
    for back in range(LOOKBACK, -1, -1):
        d = today - timedelta(days=back)
        iso = d.isoformat()
        if d.weekday() >= 5 or done.get(iso) == "-":
            continue
        final = d < today or now.hour >= FINAL_HOUR
        empty = []
        for m in MARKETS:
            if m in done.get(iso, ""):
                continue
            try:
                rows = fetch(m, d)
            except (Blocked, Unexpected) as exc:
                log(f"  {MARKETS[m]} {iso}：{exc}")
                continue
            if not rows:
                empty.append(m)
                continue
            year = data.setdefault(iso[:4], {})
            for code, (_, row) in rows.items():
                if row and code in codes:
                    year.setdefault(code, {})[iso] = (m, row)
            changed += 1
            log(f"  {MARKETS[m]} {iso}：{sum(bool(r) for _, r in rows.values())} 檔{'' if final else '（尚未定案）'}")
            if final:
                done[iso] = done.get(iso, "") + m
        # 三市場都沒有行情的過去日子＝休市，不再查
        if len(empty) == len(MARKETS) and d < today:
            done[iso] = "-"
    idx["done"] = {k: done[k] for k in sorted(done)[-2 * LOOKBACK:]}
    return changed


def official_splits(c: Client, today: date) -> dict[str, list]:
    """最近一年上市、上櫃的面額變更；查不到就用已有的，隔天再查。"""
    found: dict[str, list] = {}
    for m in "lo":
        try:
            got = c.get(URLS[f"splits_{m}"].format(a=today - timedelta(days=365), b=today), parse_splits)
        except (Blocked, Unexpected) as exc:
            log(f"  {MARKETS[m]}面額變更名單：{exc}")
            continue
        found = merge_splits(found, got)
    return found


def cmd_daily(args) -> int:
    idx = read_json(OUT / "index.json", None)
    if not idx:
        log("還沒有 K 線歷史資料，先跑 kline.py fetch 與 build")
        return 0
    now = now_taipei()
    touched = {str((now.date() - timedelta(days=i)).year) for i in (0, LOOKBACK)}
    data = {y: read_year(y) for y in touched}
    scope = set(idx.get("only") or site_codes())
    codes = scope | {c for y in data.values() for c in y}
    c = Client(tries=2, backoff=8)
    try:
        changed = update_days(idx, data, codes, now, c.day)
        splits = merge_splits(SPLITS, idx.get("splits") or {}, official_splits(c, now.date()))
    finally:
        c.close()
    for y, d in data.items():
        for code, x in splits.items():
            split_opens(x, d.get(code, {}))
        idx["ver"].update(write_year(y, d))
    idx["asOf"] = max([idx["asOf"], *(d for y in data.values() for s in y.values() for d in s)])
    write_index(idx, scope, splits)
    log(f"K 線資料到 {idx['asOf']}，本次更新 {changed} 組，{c.requests} 次請求")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--group", choices=("twse", "tpex", "old", "stock"), required=True)
    f.add_argument("--since", default="", help="只查這天以後（預設各市場查得到的最早一天）")
    f.add_argument("--end", default="", help="只查這天以前（預設昨天）")
    f.add_argument("--codes", default="", help="--group stock 要查的代號，逗號分隔")
    f.add_argument("--max-minutes", type=float, default=330)
    f.set_defaults(run=cmd_fetch)
    b = sub.add_parser("build")
    b.add_argument("--codes", default="", help="只整理並只開放這幾檔（預設全部）")
    b.set_defaults(run=cmd_build)
    sub.add_parser("daily").set_defaults(run=cmd_daily)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
