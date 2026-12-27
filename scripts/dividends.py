"""模擬投資與策略回測要用的股利、減資與最近收盤價（docs/data/invest/，前端 docs/assets/invest-data.js 讀取）。

來源（都是官方的整批報表，一次請求一個市場一年或一段期間）
    股利  mopsov.twse.com.tw  ajax_t108sb27（除權除息公告）      上市、上櫃、興櫃，依目前市場別查，2005 年起
    核對  www.twse.com.tw     TWT49U（除權除息計算結果表）       上市
          www.tpex.org.tw     bulletin/exDailyQ（除權除息計算結果） 上櫃
    減資  www.twse.com.tw     TWTAUU 與 TWTAVUDetail（減資恢復買賣參考價） 上市
          www.tpex.org.tw     bulletin/revivt（減資恢復買賣參考價）       上櫃
    面額變更不在這裡，用 K 線資料的 splits（docs/data/kline/index.json）。

合併規則
    - 上市、上櫃：那天真的有除權息，以交易所的計算結果表為準。公告裡有、計算結果表沒有的（改期、取消）不採用；
      計算結果表有、公告沒有的，用計算結果表的金額補上。
    - 興櫃沒有計算結果表，直接用公告。
    - 用「除權息前收盤 → 參考價」反算一次金額，對不起來的記在 doubt，頁面會標出來，不當作沒有配息。
    - 現金增資當作沒有認購，不列入。

輸出
    index.json      {asOf, checked, base, years, ver, redFrom, missing: [[市場, 起, 迄]], doubt: {代號: [[日期, 說明]]}}
    div-base.json   base 年底以前；div-<年>.json 之後每年一份。每日更新只改寫今年這份
        {代號: [[日期, 每股現金, 每股配股, 減資換發比例, 減資每股退款], ...]}，尾端的 0 省略
    last.json       {asOf, p: {代號: [日期, 收盤價 × 100]}}

用法
    python dividends.py daily     每日更新今年的股利與減資（一天查一次就好，查過就略過）
    python dividends.py last      由 K 線資料整理每檔最近收盤價（不連網）
    python dividends.py fetch     把歷年報表抓進 invest_raw/（可中斷續跑），build 把它整理成 docs/data/invest/

抓取用 Scrapling 的一般 HTTP 請求（kline.Client），一次一個、固定間隔，被限流就放慢。
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

import kline
from kline import Blocked, Client, Unexpected, _json, is_stock
from util import DATA_DIR, ROOT, log, now_taipei, num, read_json

OUT = DATA_DIR / "invest"
RAW = ROOT / "invest_raw"
FIRST_YEAR = 2005   # 公告從民國 94 年才有資料
T, O = "https://www.twse.com.tw/rwd/zh/", "https://www.tpex.org.tw/www/zh-tw/"
MOPS = "https://mopsov.twse.com.tw/mops/web/ajax_t108sb27"
KINDS = {"l": "sii", "o": "otc", "e": "rotc"}
NAMES = {"l": "上市", "o": "上櫃", "e": "興櫃"}
# 上市的計算結果表一次查整年會逾時，除權息旺季切細一點
CHUNKS = (("0101", "0531"), ("0601", "0630"), ("0701", "0715"), ("0716", "0731"), ("0801", "0815"), ("0816", "0831"), ("0901", "1231"))
PAR = 10.0
# 減資表從哪天起有資料（更早的年份查出來是空的）；興櫃沒有減資的整批報表
RED_FROM = {"l": "2011-01-01", "o": "2013-01-01"}


# ---------------------------------------------------------------- 解析

def iso(s) -> str | None:
    """115/07/01、1150701、115年07月01日 → 2026-07-01"""
    m = re.fullmatch(r"\s*(\d{2,3})\s*[/年.]?\s*(\d{1,2})\s*[/月.]?\s*(\d{1,2})\s*日?\s*", str(s or ""))
    if not m:
        return None
    try:
        return date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def val(s) -> float:
    return num(str(s or "").replace(",", "").strip()) or 0.0


def flat(table) -> list[list[str]]:
    """HTML 表格攤平：rowspan、colspan 的格子每一格都填上同樣的字。"""
    out, span = [], {}

    def carry(row, i):
        while i in span and span[i][0] > 0:
            row.append(span[i][1])
            span[i][0] -= 1
            i += 1
        return i

    for tr in table.find_all("tr"):
        row, i = [], 0
        for c in tr.find_all(["td", "th"], recursive=False):
            i = carry(row, i)
            v = " ".join(c.get_text(" ", strip=True).split())
            rows, cols = int(c.get("rowspan") or 1), int(c.get("colspan") or 1)
            for _ in range(cols):
                row.append(v)
                if rows > 1:
                    span[i] = [rows - 1, v]
                i += 1
        carry(row, i)
        out.append(row)
    return out


def parse_mops_html(text: str) -> list[list[str]]:
    s = BeautifulSoup(text, "html.parser")
    best = max(s.find_all("table"), key=lambda x: len(x.find_all("tr")), default=None)
    if best is None or "公司代號" not in best.get_text():
        if "查無" in text or "無符合" in text:
            return []
        raise Unexpected("除權除息公告沒有表格：" + " ".join(s.get_text(" ").split())[:120])
    return flat(best)


MOPS_COLS = {
    "stk1": "盈餘轉增資配股(元/股)", "stk2": "法定盈餘公積、資本公積轉增資配股(元/股)", "exr": "除權交易日",
    "cash1": "盈餘分配之股東現金股利(元/股)", "cash2": "法定盈餘公積、資本公積發放之現金(元/股)", "exd": "除息交易日",
    "par": "普通股每股面額", "said": "公告日期", "at": "公告時間",
}


def read_mops(rows: list[list[str]]) -> list[dict]:
    """除權除息公告 → [{c, d, cash, stk, par, said}]；除權與除息日不同時拆成兩筆。"""
    if not rows:
        return []
    ix: dict[str, int] = {}
    heads = 0
    for r in rows[:4]:
        if is_stock(r[0][:4]) or re.match(r"\d", r[0]):
            break
        heads += 1
        for i, v in enumerate(r):
            for k, name in MOPS_COLS.items():
                if re.sub(r"\s", "", v) == name:
                    ix[k] = i
    lack = set(MOPS_COLS) - set(ix)
    if lack:
        raise Unexpected(f"除權除息公告的欄位變了，找不到 {sorted(lack)}")
    out = []
    for r in rows[heads:]:
        code = r[0].strip()
        if not is_stock(code) or len(r) <= max(ix.values()):
            continue
        m = re.search(r"([\d.]+)\s*元", r[ix["par"]])
        par = float(m[1]) if m and float(m[1]) > 0 else PAR
        cash = val(r[ix["cash1"]]) + val(r[ix["cash2"]])
        stk = (val(r[ix["stk1"]]) + val(r[ix["stk2"]])) / par
        exd, exr = iso(r[ix["exd"]]), iso(r[ix["exr"]])
        said = f"{iso(r[ix['said']]) or ''} {r[ix['at']]}"
        if cash > 0 and exd:
            out.append({"c": code, "d": exd, "cash": round(cash, 8), "stk": 0.0, "said": said})
        if stk > 0 and exr:
            out.append({"c": code, "d": exr, "cash": 0.0, "stk": round(stk, 8), "said": said})
    return out


def tables(d: dict) -> list[list]:
    """證交所、櫃買 JSON → [[欄名, 列, 列…], …]；沒有資料是 []。"""
    s = str(d.get("stat") or "")
    if s and s.lower() != "ok":
        if any(x in s for x in ("沒有符合", "無相關資料", "查無")):
            return []
        raise Unexpected("stat " + s[:60])
    return [[t["fields"]] + t["data"] for t in d.get("tables") or [d] if t.get("data")]


def _ix(fields: list, **want: str) -> dict[str, int]:
    names = [re.sub(r"\s", "", str(f)) for f in fields]
    try:
        return {k: names.index(v) for k, v in want.items()}
    except ValueError as exc:
        raise Unexpected(f"欄位變了：{exc}") from exc


def read_twse_ex(tbs: list[list]) -> list[dict]:
    """TWT49U → [{c, d, prev, ref, kind}]"""
    out = []
    for t in tbs:
        ix = _ix(t[0], d="資料日期", c="股票代號", prev="除權息前收盤價", ref="除權息參考價", kind="權/息", v="權值+息值")
        for r in t[1:]:
            code = str(r[ix["c"]]).strip()
            if is_stock(code) and iso(r[ix["d"]]):
                out.append({"c": code, "d": iso(r[ix["d"]]), "prev": val(r[ix["prev"]]), "ref": val(r[ix["ref"]]),
                            "kind": str(r[ix["kind"]]).replace("除", ""), "v": val(r[ix["v"]])})
    return out


def read_tpex_ex(tbs: list[list]) -> list[dict]:
    """exDailyQ → 同上，另有現金股利與無償配股（官方直接給）"""
    out = []
    for t in tbs:
        ix = _ix(t[0], d="除權息日期", c="代號", prev="除權息前收盤價", ref="除權息參考價", kind="權/息", v="權值+息值",
                 cash="現金股利", stk="每仟股無償配股")
        for r in t[1:]:
            code = str(r[ix["c"]]).strip()
            if is_stock(code) and iso(r[ix["d"]]):
                out.append({"c": code, "d": iso(r[ix["d"]]), "prev": val(r[ix["prev"]]), "ref": val(r[ix["ref"]]),
                            "kind": str(r[ix["kind"]]).replace("除", ""), "v": val(r[ix["v"]]),
                            "cash": val(r[ix["cash"]]), "stk": val(r[ix["stk"]]) / 1000})
    return out


def read_tpex_red(tbs: list[list]) -> list[dict]:
    """revivt → [{c, d, ratio, refund, prev, ref}]；換發比例與退款在明細 HTML 裡。"""
    out = []
    for t in tbs:
        ix = _ix(t[0], d="恢復買賣日期", c="股票代號", prev="最後交易日之收盤價格", ref="減資恢復買賣開始日參考價格", det="詳細資料")
        for r in t[1:]:
            code, day = str(r[ix["c"]]).strip(), iso(r[ix["d"]])
            if not (is_stock(code) and day):
                continue
            txt = BeautifulSoup(str(r[ix["det"]]), "html.parser").get_text(" ").replace("\xa0", " ")
            a = re.search(r"每壹仟股換發新股票:?\s*([\d.,]+)", txt)
            b = re.search(r"每股退還股款:?\s*([\d.,]+)", txt)
            out.append({"c": code, "d": day, "ratio": val(a[1]) / 1000 if a else 0, "refund": val(b[1]) if b else 0,
                        "prev": val(r[ix["prev"]]), "ref": val(r[ix["ref"]])})
    return out


def read_twse_red(tbs: list[list], detail) -> list[dict]:
    """TWTAUU → 同上；detail(代號, 檔案日期) 回傳 TWTAVUDetail 的 JSON 或 None"""
    out = []
    for t in tbs:
        ix = _ix(t[0], d="恢復買賣日期", c="股票代號", prev="停止買賣前收盤價格", ref="恢復買賣參考價", det="詳細資料")
        for r in t[1:]:
            code, day = str(r[ix["c"]]).strip(), iso(r[ix["d"]])
            if not (is_stock(code) and day):
                continue
            det = str(r[ix["det"]]).split(",")
            x = {"c": code, "d": day, "ratio": 0.0, "refund": 0.0, "prev": val(r[ix["prev"]]), "ref": val(r[ix["ref"]])}
            x.update(read_red_detail(detail(code, det[1].strip()) if len(det) > 1 else None))
            out.append(x)
    return out


def read_red_detail(d: dict | None) -> dict:
    """TWTAVUDetail：一列資料，欄名帶冒號、數字帶單位（900.00000000 股、1.000000 元/股）"""
    if not d or not d.get("data"):
        return {}
    row = {re.sub(r"[\s:：]", "", str(k)): v for k, v in zip(d.get("fields") or [], d["data"][0])}
    if "每壹仟股換發新股票" not in row or "每股退還股款" not in row:
        raise Unexpected(f"減資明細的欄位變了：{list(row)[:6]}")

    def first(v):
        m = re.search(r"[\d,]*\.?\d+", str(v or ""))
        return val(m[0]) if m else 0.0

    x = {"ratio": round(first(row["每壹仟股換發新股票"]) / 1000, 8), "refund": first(row["每股退還股款"]),
         "cash": first(row.get("原股每股配發現金股利"))}
    return {k: v for k, v in x.items() if v}


# ---------------------------------------------------------------- 合併

def off(prev: float, ref: float, cash: float, stk: float) -> float:
    """用金額算出的參考價和官方參考價差多少（比例）"""
    return abs((prev - cash) / (1 + stk) / ref - 1) if ref else 1.0


def merge_mops(items: list[dict]) -> dict[str, dict[str, dict]]:
    """同一檔同一天：重複公告只算一次；金額不同的加總，另外留下各筆供核對時挑選。"""
    seen: dict[tuple, dict] = {}
    for x in items:
        k = (x["c"], x["d"], x["cash"], x["stk"])
        if k not in seen or x["said"] > seen[k]["said"]:
            seen[k] = x
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for x in sorted(seen.values(), key=lambda x: x["said"]):
        e = out[x["c"]].setdefault(x["d"], {"cash": 0.0, "stk": 0.0, "cashes": [], "stks": []})
        if x["cash"]:
            e["cashes"].append(x["cash"])
        if x["stk"]:
            e["stks"].append(x["stk"])
        e["cash"], e["stk"] = sum(e["cashes"]), sum(e["stks"])
    return out


def settle(mops: dict, ex: list[dict], red: list[dict], market_at, covered) -> tuple[dict, dict, dict]:
    """
    合併成 {代號: {日期: [cash, stk, ratio, refund]}} 與 doubt。
    market_at(代號, 日期) → 那天在哪個市場成交（l/o/e，沒有成交是 None）；covered(市場, 日期) → 計算結果表有沒有涵蓋那天。
    """
    out: dict[str, dict[str, list]] = defaultdict(dict)
    doubt: dict[str, list] = defaultdict(list)
    st: dict[str, int] = defaultdict(int)
    official = {(x["c"], x["d"]): x for x in ex}
    for (code, d), x in official.items():
        e = mops.get(code, {}).get(d)
        prev, ref = x["prev"], x["ref"]
        opts = []
        if "cash" in x:
            opts.append((x["cash"], x["stk"]))
        if e:
            opts += [(e["cash"], e["stk"])]
            cs, ss = e["cashes"] or [0.0], e["stks"] or [0.0]
            if len(cs) > 1 or len(ss) > 1:   # 更正公告：最後一筆優先
                opts += [(c, s) for c in reversed(cs) for s in reversed(ss)]
        if x["kind"] == "息":
            opts = [(c, 0.0) for c, s in opts] + [(round(x["v"], 6), 0.0)]
        if not opts:
            # 只有現金增資的除權：沒有配息也沒有配股
            if x["kind"] == "權":
                st["只有現增"] += 1
                continue
            opts = [(0.0, 0.0)]
        # 有現金增資時參考價還含認購權利，只能確認差距不大；取最接近的一組
        cash, stk = min(opts, key=lambda p: (round(off(prev, ref, *p), 3), opts.index(p)))
        if not cash and not stk:
            st["只有現增"] += 1
            if x["kind"] != "權":
                doubt[code].append([d, "這天有除權息，但查不到每股金額，沒有算進去"])
            continue
        gap = off(prev, ref, cash, stk)
        if gap > 0.012 and x["kind"] == "息":
            doubt[code].append([d, f"查到的股利和交易所參考價對不上（差 {gap * 100:.1f}%）"])
        st["核對相符" if gap <= 0.004 else "有差距"] += 1
        out[code][d] = [cash, stk, 0, 0]
    def halted(d: str, resume: str) -> bool:
        """除息日落在減資停止買賣期間：計算結果表不列，參考價併在減資的恢復買賣參考價裡"""
        return 0 <= (date.fromisoformat(resume) - date.fromisoformat(d)).days <= 30

    resumes: dict[str, list[str]] = defaultdict(list)
    for x in red:
        resumes[x["c"]].append(x["d"])
    for code, days in mops.items():
        for d, e in days.items():
            if (code, d) in official:
                continue
            m = market_at(code, d)
            if m in ("l", "o") and covered(m, d) and not any(halted(d, z) for z in resumes[code]):
                st["公告有、交易所沒有"] += 1
                continue
            out[code][d] = [e["cash"], e["stk"], 0, 0]
            st["只有公告"] += 1
    for x in red:
        ratio, refund = x["ratio"], x["refund"]
        if not ratio and x["prev"] and x["ref"]:
            ratio = round(x["prev"] / x["ref"], 6)   # 彌補虧損：參考價＝前收盤 ÷ 換股率
            st["減資用參考價推算"] += 1
        if not 0 < ratio < 1.0001:
            continue
        r = out[x["c"]].setdefault(x["d"], [0, 0, 0, 0])
        paid = sum(v[0] for d, v in out[x["c"]].items() if halted(d, x["d"]) and (x["c"], d) not in official)
        if not paid:                      # 公告沒有、減資明細有寫的現金股利
            r[0] = paid = x.get("cash", 0)
        r[2], r[3] = round(ratio, 8), round(refund, 8)
        want = (x["prev"] - paid - refund) / ratio
        if x["ref"] and abs(want / x["ref"] - 1) > 0.02:
            doubt[x["c"]].append([x["d"], "減資的換發比例和參考價對不上"])
        st["減資"] += 1
    return out, doubt, dict(st)


# ---------------------------------------------------------------- 站內資料

def site_codes() -> set[str]:
    return {r["c"] for r in read_json(DATA_DIR / "latest.json", [])}


def market_lookup(codes: set[str]):
    """由 K 線資料查某檔某天在哪個市場；前後 10 天內沒有成交就回 None"""
    idx = read_json(kline.OUT / "index.json", {})
    cache: dict[str, tuple[list[str], list[str]]] = {}

    def load(code: str):
        base = read_json(kline.OUT / "d" / f"{code}.json", None)
        rows = [(d, m) for d, m, _ in kline.decode_base(base)] if base else []
        for y in idx.get("years", []):
            doc = years.setdefault((y, code[:2]), read_json(kline.OUT / "y" / y / f"{code[:2]}.json", {}) or {})
            rows += [(doc["dates"][r[0]], r[1]) for r in (doc.get("s") or {}).get(code, [])]
        return [d for d, _ in rows], [m for _, m in rows]

    years: dict = {}
    from bisect import bisect_left

    def at(code: str, d: str) -> str | None:
        if code not in codes:
            return None
        if code not in cache:
            cache[code] = load(code)
        days, ms = cache[code]
        i = bisect_left(days, d)
        for j in (i, i - 1):
            if 0 <= j < len(days) and abs((date.fromisoformat(days[j]) - date.fromisoformat(d)).days) <= 10:
                return ms[j]
        return None

    return at


def dump(path, obj) -> str:
    blob = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8") != blob:
        path.write_text(blob, encoding="utf-8")
    return hashlib.sha1(blob.encode()).hexdigest()[:8]


def pack(days: dict[str, list]) -> list[list]:
    out = []
    for d in sorted(days):
        r = [d, *days[d]]
        while len(r) > 2 and not r[-1]:
            r.pop()
        out.append(r)
    return out


def cmd_last(_args) -> int:
    idx = read_json(kline.OUT / "index.json", None)
    if not idx:
        return 0
    codes, p = site_codes(), {}
    for y in sorted(idx["years"]):
        for f in sorted((kline.OUT / "y" / y).glob("*.json")):
            doc = read_json(f, {})
            for c, rows in doc.get("s", {}).items():
                if rows and c in codes:
                    p[c] = [doc["dates"][rows[-1][0]], rows[-1][5]]
    dump(OUT / "last.json", {"asOf": idx["asOf"], "p": dict(sorted(p.items()))})
    log(f"最近收盤價 {len(p)} 檔，到 {idx['asOf']}")
    return 0


# ---------------------------------------------------------------- 抓取

class Web(Client):
    """多一個表單查詢（公開資訊觀測站）"""

    def text(self, url: str) -> str:
        if "#" not in url:
            return super().text(url)
        kind, year = url.split("#")[1].split("-")
        host = "mopsov.twse.com.tw"
        gap = kline.DELAY.setdefault(host, 6.0) - (time.monotonic() - self._last.get(host, -1e9))
        if gap > 0:
            time.sleep(gap)
        self._last[host] = time.monotonic()
        self.requests += 1
        form = {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "TYPEK": kind, "year": str(int(year) - 1911),
                "month": "", "b_date": "", "e_date": "", "type": ""}
        try:
            r = self.s.post(MOPS, data=form)
        except Exception as exc:  # noqa: BLE001
            raise Unexpected(f"連線失敗：{exc!r:.120}") from exc
        body = r.body if isinstance(r.body, bytes) else str(r.body).encode()
        text = body.decode("utf-8", "replace")
        if r.status in (307, 403, 429) or "查詢過於頻繁" in text or "Overrun" in text:
            kline.DELAY[host] = min(kline.MAX_DELAY, kline.DELAY[host] * 1.25)
            raise Blocked(f"HTTP {r.status} {kind} {year}")
        if r.status != 200:
            raise Unexpected(f"HTTP {r.status} {kind} {year}")
        return text


def jobs(year: int) -> list[tuple[str, str, object]]:
    js = lambda t: tables(_json(t))  # noqa: E731
    out = [(f"mops-{k}-{year}", f"{MOPS}#{k}-{year}", parse_mops_html) for k in KINDS.values()]
    out += [(f"twseex-{year}-{a}", f"{T}exRight/TWT49U?startDate={year}{a}&endDate={year}{b}&response=json", js) for a, b in CHUNKS]
    if year >= 2007:
        out.append((f"tpexred-{year}", f"{O}bulletin/revivt?startDate={year}/01/01&endDate={year}/12/31&response=json", js))
        out.append((f"tpexex-{year}", f"{O}bulletin/exDailyQ?startDate={year}/01/01&endDate={year}/12/31&response=json", js))
    if year >= 2011:    # 證交所的減資資料從民國 100 年起才有
        out.append((f"twsered-{year}", f"{T}reducation/TWTAUU?startDate={year}0101&endDate={year}1231&response=json", js))
    return out


def detail_url(code: str, day: str) -> str:
    return f"{T}reducation/TWTAVUDetail?STK_NO={code}&FILE_DATE={day}&response=json"


def collect(year: int, get) -> tuple[list, list, list, dict]:
    """一年份：get(名稱, 網址, 解析) → 資料，查不到是 None。回傳 (公告, 計算結果, 減資, 缺哪些)"""
    mops, ex, red, lack = [], [], [], {}
    for name, url, parse in jobs(year):
        d = get(name, url, parse)
        src = name.split("-")[0]
        if d is None:
            lack[name] = True
        elif src == "mops":
            mops += read_mops(d)
        elif src == "twseex":
            ex += read_twse_ex(d)
        elif src == "tpexex":
            ex += read_tpex_ex(d)
        elif src == "tpexred":
            red += read_tpex_red(d)
        else:
            red += read_twse_red(d, lambda c, f: get(f"twsereddet-{c}-{f}", detail_url(c, f), _json))
    return mops, ex, red, lack


def raw_get(fetcher=None):
    def get(name, url, parse):
        p = RAW / f"{name}.json.gz"
        if p.exists():
            return json.loads(gzip.decompress(p.read_bytes()))
        d = fetcher(name, url, parse) if fetcher else None
        if d is not None:
            RAW.mkdir(exist_ok=True)
            p.write_bytes(gzip.compress(json.dumps(d, ensure_ascii=False).encode()))
        return d
    return get


def web_get(c: Web):
    def get(name, url, parse):
        try:
            d = c.get(url, parse)
        except (Blocked, Unexpected) as exc:
            log(f"  {name} 查不到：{exc}")
            return None
        return d
    return get


def cmd_fetch(args) -> int:
    c = Web(tries=4, backoff=10)
    end = time.monotonic() + args.max_minutes * 60
    get = raw_get(lambda *a: web_get(c)(*a) if time.monotonic() < end else None)
    try:
        for y in range(now_taipei().year, FIRST_YEAR - 1, -1):
            log(f"{y} 缺 {list(collect(y, get)[3])}")
    finally:
        c.close()
    return 0


def spans(lack: dict[int, dict]) -> list[list[str]]:
    """查不到的公告 → [[市場, 起, 迄], …]，相鄰年份合併"""
    out = []
    for m, k in KINDS.items():
        ys = sorted(y for y, x in lack.items() if f"mops-{k}-{y}" in x)
        for y in ys:
            if out and out[-1][0] == m and out[-1][2] == f"{y - 1}-12-31":
                out[-1][2] = f"{y}-12-31"
            else:
                out.append([m, f"{y}-01-01", f"{y}-12-31"])
    return out


def write(year_docs: dict[str, dict], idx: dict, codes: set[str]) -> None:
    for k, doc in year_docs.items():
        idx["ver"][k] = dump(OUT / f"div-{k}.json", {c: pack(doc[c]) for c in sorted(doc) if c in codes and doc[c]})
    idx["doubt"] = {c: v for c, v in sorted(idx["doubt"].items()) if c in codes and v}
    dump(OUT / "index.json", idx)


def cmd_build(_args) -> int:
    now = now_taipei()
    codes, at = site_codes(), None
    at = market_lookup(codes)
    asof = read_json(kline.OUT / "index.json", {})["asOf"]
    get, base = raw_get(), now.year - 1
    lack: dict[int, dict] = {}
    mops, ex, red = [], [], []
    for y in range(FIRST_YEAR, now.year + 1):
        m, e, r, lack[y] = collect(y, get)
        mops, ex, red = mops + m, ex + e, red + r
        log(f"{y} 公告 {len(m)}、計算結果 {len(e)}、減資 {len(r)}，缺 {list(lack[y])}")

    # 公告的年度是權利分派基準日的年度，除權息日可能落在隔年，所以全部年度放在一起合併
    def covered(m: str, d: str) -> bool:
        x = lack.get(int(d[:4]), {})
        return d <= asof and not any(k.startswith("twseex" if m == "l" else "tpexex") for k in x) and (m == "l" or d >= "2008-01-01")   # 櫃買的結果表從 2007-12 才有資料

    pick = lambda xs: [x for x in xs if x["c"] in codes]  # noqa: E731
    ev, doubt, st = settle(merge_mops(pick(mops)), pick(ex), pick(red), at, covered)
    log(f"合併 {st}")
    docs: dict[str, dict] = {"base": defaultdict(dict), str(now.year): defaultdict(dict)}
    for c, days in ev.items():
        for d, v in days.items():
            docs["base" if int(d[:4]) <= base else str(now.year)][c][d] = v
    idx = {"asOf": asof, "checked": now.isoformat(timespec="minutes"), "base": base, "years": [str(now.year)], "ver": {}, "redFrom": RED_FROM,
           "missing": spans(lack), "doubt": doubt}
    write(docs, idx, codes)
    return cmd_last(None)


def cmd_daily(args) -> int:
    idx = read_json(OUT / "index.json", None)
    if not idx:
        log("還沒有股利歷史資料")
        return 0
    now = now_taipei()
    seen = datetime.fromisoformat(idx["checked"])
    if not args.force and seen.date() == now.date():
        log("今天查過股利了")
        return 0
    codes = site_codes()
    at = market_lookup(codes)
    asof = read_json(kline.OUT / "index.json", {})["asOf"]
    year = now.year
    c = Web(tries=3, backoff=8)
    # 還沒到的期間不用查
    chunks_get = web_get(c)

    def get(name, url, parse):
        if name.startswith("twseex") and f"{year}{name[-4:]}" > now.strftime("%Y%m%d"):
            return []
        return chunks_get(name, url, parse)

    try:
        mops, ex, red, lack = collect(year, get)
        # 公告的年度是基準日的年度：年初的除權息可能列在去年，年底也可能先公告明年的。
        # 今年這份每次整份重寫，所以去年的公告整年都要一起查，不然興櫃年初的除息會消失
        for y in [year - 1] + ([year + 1] if now.month == 12 else []):
            mops += collect_mops(y, get)
    finally:
        c.close()
    if lack:
        log(f"有查不到的來源，這次不更新，明天再查：{list(lack)}")
        return 1
    ev, dt, st = settle(merge_mops([x for x in mops if x["c"] in codes and x["d"] >= f"{year}-01-01"]), [x for x in ex if x["c"] in codes],
                        [x for x in red if x["c"] in codes], at, lambda m, d: d <= asof)
    log(f"{year} {st}，{c.requests} 次請求")
    for code in list(idx["doubt"]):
        idx["doubt"][code] = [x for x in idx["doubt"][code] if x[0] < f"{year}-01-01"]
    for code, v in dt.items():
        idx["doubt"].setdefault(code, []).extend(v)
    if str(year) not in idx["years"]:
        # 換年：去年那份在十二月時先放了今年的公告，改由今年這份提供
        prev = idx["years"][-1]
        old = read_json(OUT / f"div-{prev}.json", {})
        idx["ver"][prev] = dump(OUT / f"div-{prev}.json", {k: w for k, v in old.items() if (w := [x for x in v if x[0] < f"{year}-01-01"])})
        idx["years"] = [*idx["years"], str(year)]
    idx["asOf"], idx["checked"] = asof, now.isoformat(timespec="minutes")
    write({str(year): ev}, idx, codes)
    return 0


def collect_mops(year: int, get) -> list[dict]:
    out = []
    for k in KINDS.values():
        out += read_mops(get(f"mops-{k}-{year}", f"{MOPS}#{k}-{year}", parse_mops_html) or [])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--max-minutes", type=float, default=300)
    f.set_defaults(run=cmd_fetch)
    sub.add_parser("build").set_defaults(run=cmd_build)
    d = sub.add_parser("daily")
    d.add_argument("--force", action="store_true", help="今天查過也再查一次")
    d.set_defaults(run=cmd_daily)
    sub.add_parser("last").set_defaults(run=cmd_last)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
