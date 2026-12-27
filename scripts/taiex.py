"""大盤：發行量加權股價指數（不含股息）和報酬指數（含股息），策略回測用來和名單比較。

來源  www.twse.com.tw  TAIEX/MI_5MINS_HIST（每日開高低收，一次一個月）、TAIEX/MFI94U（報酬指數，一次一個月，2003 起）
輸出  docs/data/invest/taiex.json  {asOf, d: [日序, 相隔天數, ...], p: [加權指數 ×100, 增減, ...], t: [報酬指數 ×100, 增減, ...]}
      日序是 1970-01-01 起的天數，三個陣列一樣長。

用法
    python taiex.py fill [--start 2004-02] [--max-minutes 100]   補歷史，可中斷續跑
    python taiex.py daily                                        每日更新：重查這個月（月初連上個月）
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta
from itertools import accumulate

import kline as K
from util import DATA_DIR, log, num, read_json

OUT = DATA_DIR / "invest" / "taiex.json"
EPOCH = date(1970, 1, 1)
URLS = {"p": "https://www.twse.com.tw/rwd/zh/TAIEX/MI_5MINS_HIST?date={d:%Y%m}01&response=json",
        "t": "https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?date={d:%Y%m}01&response=json"}


def parse(text: str, kind: str, first: date) -> dict[str, float]:
    """一個月的指數 → {日期: 收盤指數}"""
    doc = K._json(text)
    if doc.get("stat") != "OK":
        if "沒有符合" in str(doc.get("stat")):
            return {}
        raise K.Unexpected(f"大盤指數 {first:%Y-%m}：{doc.get('stat')}")
    fields = [str(f).replace(" ", "") for f in doc.get("fields") or []]
    want = "收盤指數" if kind == "p" else "發行量加權股價報酬指數"
    col = next((i for i, f in enumerate(fields) if want in f), None)
    if col is None or "日" not in fields[0]:
        raise K.Unexpected(f"大盤指數欄位不符：{fields}")
    out = {}
    for r in doc.get("data") or []:
        y, m, d = (int(x) for x in str(r[0]).strip().split("/"))
        day, v = date(y + 1911, m, d), num(r[col])
        if (day.year, day.month) != (first.year, first.month) or not v or v <= 0:
            raise K.Unexpected(f"大盤指數 {first:%Y-%m} 內容不符：{r}")
        out[day.isoformat()] = v
    return out


def pack(days: dict[str, list]) -> dict:
    keys = sorted(d for d, v in days.items() if v[0] and v[1])
    diff = lambda xs: [x - y for x, y in zip(xs, [0, *xs])]
    return {"asOf": keys[-1], "d": diff([(date.fromisoformat(d) - EPOCH).days for d in keys]),
            "p": diff([round(days[d][0] * 100) for d in keys]), "t": diff([round(days[d][1] * 100) for d in keys])}


def unpack(doc: dict | None) -> dict[str, list]:
    if not doc:
        return {}
    d, p, t = (list(accumulate(doc[k])) for k in "dpt")
    return {(EPOCH + timedelta(days=a)).isoformat(): [b / 100, c / 100] for a, b, c in zip(d, p, t)}


def write(days: dict[str, list]) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(pack(days), separators=(",", ":")) + "\n")


def month(c: K.Client, days: dict[str, list], first: date) -> int:
    got = {k: c.get(u.format(d=first), lambda t, k=k: parse(t, k, first)) for k, u in URLS.items()}
    if set(got["p"]) != set(got["t"]):
        log(f"  {first:%Y-%m} 兩個指數的日期不同：{sorted(set(got['p']) ^ set(got['t']))}，只留兩邊都有的")
    both = got["p"].keys() & got["t"].keys()
    for d in both:
        days[d] = [got["p"][d], got["t"][d]]
    return len(both)


def cmd_fill(args) -> int:
    K.DELAY["www.twse.com.tw"] = 3.0
    days = unpack(read_json(OUT))
    have = {d[:7] for d in days}
    stop = time.monotonic() + args.max_minutes * 60
    c = K.Client()
    m = date.today().replace(day=1)
    try:
        while f"{m:%Y-%m}" >= args.start and time.monotonic() < stop:
            if f"{m:%Y-%m}" not in have:
                n = month(c, days, m)
                log(f"{m:%Y-%m} {n} 天")
                write(days)
            m = (m - timedelta(days=1)).replace(day=1)
    finally:
        c.close()
    return 0


def cmd_daily(_args) -> int:
    days = unpack(read_json(OUT))
    before = len(days)
    today = date.today()
    first = today.replace(day=1)
    c = K.Client()
    try:
        for m in ([(first - timedelta(days=1)).replace(day=1)] if today.day <= 7 else []) + [first]:
            month(c, days, m)
    finally:
        c.close()
    write(days)
    log(f"大盤指數多了 {len(days) - before} 天，最新 {max(days)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fill")
    f.add_argument("--start", default="2004-02")
    f.add_argument("--max-minutes", type=float, default=100)
    f.set_defaults(run=cmd_fill)
    sub.add_parser("daily").set_defaults(run=cmd_daily)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
