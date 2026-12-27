"""每檔個股歷年的發行股數，策略回測用來算買進日當天的市值（收盤價 × 當時的發行股數）。

來源（官方的「全市場單日」報表，一次請求一天）
    上市  www.twse.com.tw  MI_QFIIS（外資及陸資投資持股統計，欄位「發行股數」）
    上櫃  www.tpex.org.tw  afterTrading/otc（上櫃股票行情，欄位「發行股數」）
    興櫃  www.tpex.org.tw  EMdes010（興櫃股票日行情表 CSV，欄位「發行股數」）
歷史部分每週查一天（該週最後一個交易日），兩次之間有變動時：遇到減資、面額變更就算在恢復買賣那天，
因為股價是那天跟著變的；其餘（增資、配股、員工認股）算在查到新股數的那天，最多晚一週。
每日更新每個交易日都查。

輸出 docs/data/invest/shares.json
    {asOf: {l, o, e}, from: {l, o, e}, s: {代號: [日序, 千股, 相隔天數, 千股增減, ...]}}
    日序是 1970-01-01 起的天數，第一筆是第一次查到的日子；增減不到 0.1% 的變動不另外記。

用法
    python shares.py fetch --market l|oe [--max-minutes 100]   補歷史：存進 shares_raw/，可中斷續跑
    python shares.py build                                     把 shares_raw/ 整理成網站資料
    python shares.py daily                                     每日更新：補上次之後的交易日
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import time
from datetime import date, timedelta
from pathlib import Path

import kline as K
from util import DATA_DIR, ROOT, log, num, read_json

OUT = DATA_DIR / "invest" / "shares.json"
RAW = ROOT / "shares_raw"
EPOCH = date(1970, 1, 1)
URLS = {
    "l": "https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS?date={d:%Y%m%d}&selectType=ALLBUT0999&response=json",
    "o": K.URLS["o"],
    "e": K.URLS["e"],
}
MIN_ROWS = {"l": 500, "o": 300, "e": 100}   # 少於這個數就是回應不完整


def _pick(rows, ic: int, ix: int) -> dict[str, int]:
    out = {}
    for r in rows:
        code, n = str(r[ic]).strip().strip('="'), num(r[ix])
        if K.is_stock(code) and n and n > 0:
            out[code] = int(n)
    return out


def parse_listed(text: str, day: date) -> dict[str, int] | None:
    d = K._json(text)
    if d.get("stat") != "OK":
        if "沒有符合" in str(d.get("stat")):
            return None
        raise K.Unexpected(f"MI_QFIIS {day}：{d.get('stat')}")
    if d.get("date") != f"{day:%Y%m%d}":
        raise K.Unexpected(f"MI_QFIIS 日期不符：要 {day}，回 {d.get('date')}")
    ix = K._index(d.get("fields") or [], {"c": "證券代號", "s": "發行股數"})
    return _pick(d.get("data") or [], ix["c"], ix["s"]) or None


def parse_otc(text: str, day: date) -> dict[str, int] | None:
    d = K._json(text)
    if d.get("date") != f"{day:%Y%m%d}":
        raise K.Unexpected(f"上櫃行情日期不符：要 {day}，回 {d.get('date')}")
    out: dict = {}
    for t in d.get("tables", []):
        names = [re.sub(r"\s", "", str(f)) for f in t.get("fields") or []]
        if t.get("data") and "代號" in names:
            out.update(_pick(t["data"], names.index("代號"), names.index("發行股數")))
    return out or None


def parse_esb(text: str, day: date) -> dict[str, int] | None:
    if not text.startswith("TITLE"):
        if "404" in text[:300]:
            return None
        raise K.Unexpected(f"興櫃行情 {day}：看不懂的回應 {text[:60]!r}")
    ix = seen = None
    rows = []
    for r in csv.reader(io.StringIO(text)):
        if r and r[0] == "DATADATE":
            m = re.search(r"(\d+)年(\d+)月(\d+)日", r[1])
            seen = date(int(m[1]) + 1911, int(m[2]), int(m[3])) if m else None
        elif r and r[0] == "HEADER":
            ix = K._index(r, {"c": "證券代號", "s": "發行股數"})
        elif r and r[0] == "BODY":
            rows.append(r)
    if seen != day or not ix:
        raise K.Unexpected(f"興櫃行情日期或欄位不符：要 {day}，回 {seen}")
    return _pick(rows, ix["c"], ix["s"]) or None


PARSERS = {"l": parse_listed, "o": parse_otc, "e": parse_esb}


def get_day(c: K.Client, m: str, d: date) -> dict[str, int] | None:
    x = c.get(URLS[m].format(d=d), lambda t: PARSERS[m](t, d))
    if x is not None and len(x) < MIN_ROWS[m]:
        raise K.Unexpected(f"{d} {K.MARKETS[m]}只有 {len(x)} 檔")
    return x


def samples(days: list[str]) -> tuple[list[str], list[str]]:
    """交易日清單 → (每月最後一天, 其餘每週最後一天)"""
    month, week = {}, {}
    for d in sorted(days):
        month[d[:7]] = d
        week[date.fromisoformat(d).isocalendar()[:2]] = d
    first = sorted(set(month.values()) | {min(days)})
    return first, sorted(set(week.values()) - set(first))


def cmd_fetch(args) -> int:
    K.DELAY.update({"www.twse.com.tw": 3.0, "www.tpex.org.tw": 1.5})
    plan = json.loads((RAW / "days.json").read_text())
    stop = time.monotonic() + args.max_minutes * 60
    c = K.Client()
    fails = 0
    try:
        for part in (0, 1):
            for m in args.market:
                todo = [d for d in reversed(samples(plan[m])[part]) if not (RAW / m / f"{d}.json.gz").exists()]
                log(f"{K.MARKETS[m]} 第 {part + 1} 輪：{len(todo)} 天")
                for i, d in enumerate(todo):
                    if time.monotonic() > stop or fails >= 5:
                        log("時間到或連續失敗，先停")
                        return 0
                    try:
                        x = get_day(c, m, date.fromisoformat(d))
                        fails = 0
                    except (K.Blocked, K.Unexpected, ValueError) as exc:
                        fails += 1
                        log(f"  {d} {exc}")
                        continue
                    p = RAW / m / f"{d}.json.gz"
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(gzip.compress(json.dumps(x, separators=(",", ":")).encode(), mtime=0))
                    if i % 40 == 0:
                        log(f"  {d} {len(x or {})} 檔")
    finally:
        c.close()
    log("全部查完")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--market", required=True)
    f.add_argument("--max-minutes", type=float, default=100)
    f.set_defaults(run=cmd_fetch)
    a = ap.parse_args()
    raise SystemExit(a.run(a))
