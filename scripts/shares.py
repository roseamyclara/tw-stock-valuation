"""每檔個股歷年的發行股數，策略回測用來算買進日當天的市值（收盤價 × 當時的發行股數）。

來源（官方的「全市場單日」報表，一次請求一天）
    上市  www.twse.com.tw  MI_QFIIS（外資及陸資投資持股統計，欄位「發行股數」）
    上櫃  www.tpex.org.tw  afterTrading/otc（上櫃股票行情，欄位「發行股數」）
    興櫃  www.tpex.org.tw  EMdes010（興櫃股票日行情表 CSV，欄位「發行股數」；
          2009 年以前沒有這一欄，只有「股本」百萬元，照當時一律每股 10 元面額換算成股數）
歷史部分每月查一天（該月最後一個交易日；fetch 第二輪會再補到每週一天），變動算在查到新股數的那天；每日更新每個交易日都查。
配股、減資、面額變更例外：股價在除權日或恢復買賣日就變了，新股數卻常常晚幾週才進報表，中間照報表算，
市值會憑空少一截或多一截。查得到對應的事件時，股數改從事件那天起算（和證交所編指數的做法相同）。

輸出 docs/data/invest/shares.json
    {asOf: {l, o, e}, from: {l, o, e}, s: {代號: [日序, 千股, 相隔天數, 千股增減, ...]}}
    日序是 1970-01-01 起的天數，第一筆是第一次查到的日子；增減不到 0.1% 的變動不另外記。
    股數是 0 表示那天起報表裡沒有這檔（下市櫃或停止登錄），之後再出現才又有數字。

用法
    python shares.py fetch --market l|oe [--max-minutes 100]   補歷史：存進 shares_raw/，可中斷續跑
    python shares.py build                                     把 shares_raw/ 整理成網站資料
    python shares.py daily                                     每日更新：補上次之後的交易日
"""
from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import io
import json
import math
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
    unit = 1
    rows = []
    for r in csv.reader(io.StringIO(text)):
        if r and r[0] == "DATADATE":
            m = re.search(r"(\d+)年(\d+)月(\d+)日", r[1])
            seen = date(int(m[1]) + 1911, int(m[2]), int(m[3])) if m else None
        elif r and r[0] == "HEADER":
            old = "發行股數" not in r and "股本" in r and day.year < 2010
            unit = 100_000 if old else 1          # 股本百萬元 ÷ 每股面額 10 元
            ix = K._index(r, {"c": "證券代號", "s": "股本" if old else "發行股數"})
        elif r and r[0] == "BODY":
            rows.append(r)
    if seen != day or not ix:
        raise K.Unexpected(f"興櫃行情日期或欄位不符：要 {day}，回 {seen}")
    return {c: n * unit for c, n in _pick(rows, ix["c"], ix["s"]).items()} or None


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


# ---------------------------------------------------------------- 整理

SAME = 0.001        # 變動小於這個比例不另外記
LATE = 100          # 新股最晚在事件之後幾天進報表
GONE = 75           # 連續這麼多天查不到就當作不在市場上


def factor(e: list) -> float:
    """事件 [日期, 現金, 配股, 換發比例, 退款] 讓股數變成幾倍"""
    e = e + [0] * (5 - len(e))
    return (1 + (e[2] or 0)) * (e[3] or 1)


def resumes(rows: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """停止買賣一週以上又恢復的日子：[(恢復日, 股價變成幾倍)]，用來對上查不到的減資"""
    return [(b, q / p) for (a, p), (b, q) in zip(rows, rows[1:]) if days(a, b) >= 8 and p]


def add(seq: list[tuple[str, int]], d: str, n: int, events: list[tuple[str, float]],
        halts: list[tuple[str, float]] = (), prev: str = "") -> None:
    """把 d 這天查到的股數接到 seq [(從哪天起, 股數)] 後面；events 是 [(日期, 倍數)]，
    halts 是 resumes() 的結果，prev 是上一次查到這檔的日子"""
    if seq and seq[-1][1]:
        last_d, last = seq[-1]
        r = n / last
        if abs(r - 1) < SAME:
            return
        for e, f in events:
            # 減資、換股同時又增資：先照事件換算，剩下的差額才算在查到的那天
            if max(last_d, prev) < e < d and (f < 0.8 and r < 0.95 or f > 1.5 and r > 1.05) and abs(r / f - 1) > 0.12:
                seq.append((e, round(last * f)))
                last_d, last = seq[-1]
                r = n / last
        for e, f in reversed(events):
            if last_d < e < d and days(e, d) <= LATE and abs(f - 1) > 0.01 and abs(r - f) <= max(0.015, 0.12 * abs(f - 1)):
                d = e
                break
        else:
            # 沒有減資紀錄（上櫃 2013、上市 2011 以前和興櫃）：股數大減，而且這段期間停牌後股價跟著跳升
            for e, x in halts:
                if r < 0.9 and max(last_d, prev) < e <= d and x > 1.1 and abs(math.log(x * r)) < 0.5 * abs(math.log(r)):
                    d = e
                    break
    seq.append((d, n))


def days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def tenfold(a: int, b: int) -> bool:
    """官方報表偶爾多打或少打一個 0（例：駐龍 4572 在 2025-08 到 12 月是 400 萬股，前後都是 4,000 萬股）"""
    return any(abs(a / b / k - 1) < 0.01 for k in (10, 0.1))


def fix_typos(rows: list[tuple[str, int]], prices: list[tuple[str, float]]) -> list[tuple[str, int]]:
    """股數忽然差十倍、股價卻沒有跟著變，就是多一個或少一個 0；真的減資九成或 1 股換 10 股，股價會反向變十倍。
    錯的是進去又出來的那一段（出去或進來時可能剛好也有配股、減資，所以有一邊允許差到兩倍）；
    兩邊都找不到另一個跳動時，資料較少的那一邊是錯的。
    不是剛好十倍、但一年內跳開四倍以上又回到原來的股數，也是寫錯（例：東台 4526 在 2008-08 寫成 190 億股），用跳開前的。"""
    ds = [d for d, _ in prices]
    rows = list(rows)

    def step(i: int) -> int:
        """第 i 到 i+1 筆：股數差四倍以上而且股價沒反應，回傳 +1 或 -1；沒有就是 0"""
        r = math.log10(rows[i + 1][1] / rows[i][1])
        if abs(r) < 0.6:
            return 0
        for early in (0, 45):       # 報表可能比股價晚反映，前後各多看 45 天
            for later in (0, 45):
                a = bisect.bisect_right(ds, shift(rows[i][0], -early)) - 1
                b = bisect.bisect_left(ds, shift(rows[i + 1][0], later))
                if a >= 0 and b < len(ds) and abs(math.log10(prices[b][1] / prices[a][1]) + r) < abs(r) / 2:
                    return 0
        return 1 if r > 0 else -1

    steps = {i: k for i in range(len(rows) - 1) if (k := step(i))}
    for i, j in zip(sorted(steps), sorted(steps)[1:]):
        if steps[i] == -steps[j] and days(rows[i][0], rows[j + 1][0]) <= 400 and 0.9 < rows[j + 1][1] / rows[i][1] < 1.15 \
                and not tenfold(rows[i + 1][1], rows[i][1]) and not tenfold(rows[j + 1][1], rows[j][1]):
            for k in range(i + 1, j + 1):
                rows[k] = (rows[k][0], rows[i][1])
    steps = {i: k for i in steps if 0.69 < abs(math.log10(rows[i + 1][1] / rows[i][1])) < 1.31 and (k := step(i))}
    out = list(rows)
    for i, k in steps.items():
        if not tenfold(rows[i + 1][1], rows[i][1]):
            continue
        before = max((j for j in steps if j < i and steps[j] == -k), default=None)
        after = min((j for j in steps if j > i and steps[j] == -k), default=None)
        left, right = i - before if before is not None else None, after - i if after is not None else None
        if left is None and right is None:
            left, right = i + 1, len(rows) - 1 - i
        if right is None or (left is not None and left <= right):
            span, up = range(i - left + 1, i + 1), k > 0
        else:
            span, up = range(i + 1, i + right + 1), k < 0
        for j in span:
            d, n = rows[j]
            out[j] = (d, n * 10 if up else n // 10)
    return out


def shift(d: str, n: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def encode(seq: list[tuple[str, int]]) -> list[int]:
    out, pd, pn = [], 0, 0
    for d, n in seq:
        t, k = (date.fromisoformat(d) - EPOCH).days, round(n / 1000)
        out += [t - pd, k - pn]
        pd, pn = t, k
    return out


def decode(x: list[int]) -> list[tuple[str, int]]:
    out, d, n = [], 0, 0
    for i in range(0, len(x), 2):
        d, n = d + x[i], n + x[i + 1]
        out.append(((EPOCH + timedelta(days=d)).isoformat(), n * 1000))
    return out


def load_events() -> dict[str, list[tuple[str, float]]]:
    """每檔會改變股數的事件，由舊到新"""
    inv, out = DATA_DIR / "invest", {}
    for p in sorted(inv.glob("div-*.json")):
        for c, es in (read_json(p, {}) or {}).items():
            out.setdefault(c, []).extend((e[0], factor(e)) for e in es)
    for c, es in ((read_json(K.OUT / "index.json", {}) or {}).get("splits") or {}).items():
        out.setdefault(c, []).extend((d, float(n)) for d, n in es)
    return {c: sorted(e for e in es if abs(e[1] - 1) > 0.01) for c, es in out.items()}


def closes(code: str) -> list[tuple[str, float]]:
    """全部收盤價（元 × 100）"""
    doc = read_json(K.OUT / "d" / f"{code}.json", None)
    old = [(d, v[3]) for d, _, v in K.decode_base(doc)] if doc else []
    new = {}
    for p in sorted((K.OUT / "y").glob(f"*/{code[:2]}.json")):
        doc = read_json(p, {})
        new.update({doc["dates"][x[0]]: x[5] for x in doc["s"].get(code, [])})
    return [x for x in old if not new or x[0] < min(new)] + sorted(new.items())


def write(doc: dict) -> None:
    head = json.dumps({"asOf": doc["asOf"], "from": doc["from"]}, separators=(",", ":"))[:-1]
    body = ",\n".join(f'"{c}":{json.dumps(doc["s"][c], separators=(",", ":"))}' for c in sorted(doc["s"]) if doc["s"][c])
    OUT.write_text(f'{head},"s":{{\n{body}\n}}}}\n', encoding="utf-8")


def cmd_build(_args) -> int:
    codes, events = K.site_codes(), load_events()
    by: dict[str, dict[str, int]] = {}
    as_of, start = {}, {}
    for m in "eol":     # 同一天兩個市場都有時（轉板當天）以後面的為準
        for p in sorted((RAW / m).glob("*.json.gz")):
            x = json.loads(gzip.decompress(p.read_bytes()))
            if x:
                d = p.name[:10]
                as_of[m] = d
                start.setdefault(m, d)
                by.setdefault(d, {}).update({c: n for c, n in x.items() if c in codes})
    found: dict[str, list[tuple[str, int]]] = {}
    for d in sorted(by):
        for c, n in by[d].items():
            found.setdefault(c, []).append((d, n))
    seqs: dict[str, list] = {}
    typos = []
    for c, rows in found.items():
        prices = closes(c)
        ev, halts, q, seen = events.get(c, []), resumes(prices), [], ""
        fixed = fix_typos(rows, prices)
        typos += [f"{c} {d}" for (d, n), (_, m) in zip(rows, fixed) if n != m]
        for d, n in fixed:
            if seen and days(seen, d) > GONE:
                q.append(((date.fromisoformat(seen) + timedelta(days=1)).isoformat(), 0))
            add(q, d, n, ev, halts, seen)
            seen = d
        seqs[c] = q
    log(f"報表多一個或少一個 0，已更正 {len(typos)} 筆：{'、'.join(typos[:40])}")
    write({"asOf": as_of, "from": start, "s": {c: encode(q) for c, q in seqs.items()}})
    log(f"發行股數 {len(seqs)} / {len(codes)} 檔，{sum(map(len, seqs.values()))} 筆，{OUT.stat().st_size / 1e3:.0f} KB，{start} → {as_of}")
    return 0


def cmd_daily(_args) -> int:
    doc = json.loads(OUT.read_text(encoding="utf-8"))   # 壞檔直接報錯，不從空的開始
    codes, events, today = K.site_codes(), load_events(), K.now_taipei().date()
    seqs = {c: decode(x) for c, x in doc["s"].items()}
    c = K.Client(tries=3)
    done = []
    try:
        for m in "eol":
            d = date.fromisoformat(doc["asOf"][m])
            while (d := d + timedelta(days=1)) <= today:
                if d.weekday() > 4:
                    continue
                try:
                    x = get_day(c, m, d)
                except (K.Blocked, K.Unexpected, ValueError) as exc:
                    log(f"{K.MARKETS[m]} {d}：{exc}，下次再查")
                    break       # 不跳過：從這天起下次重查
                if not x:       # 休市，或當天的還沒公布
                    continue
                for code, n in x.items():
                    if code not in codes:
                        continue
                    q = seqs.get(code)
                    if q and q[-1][1] and tenfold(n, q[-1][1]) and not any(days(e, d.isoformat()) <= LATE for e, _ in events.get(code, [])):
                        log(f"  {code} {d} 報表寫 {n:,} 股，和前一天差十倍，不採用")
                    else:
                        add(seqs.setdefault(code, []), d.isoformat(), n, events.get(code, []))
                doc["asOf"][m] = d.isoformat()
                done.append(f"{m}{d:%m%d}")
    finally:
        c.close()
    doc["s"] = {k: encode(q) for k, q in seqs.items() if k in codes}
    write(doc)
    log(f"發行股數更新 {' '.join(done) or '沒有新的交易日'}，共 {c.requests} 次請求")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--market", required=True)
    f.add_argument("--max-minutes", type=float, default=100)
    f.set_defaults(run=cmd_fetch)
    sub.add_parser("build").set_defaults(run=cmd_build)
    sub.add_parser("daily").set_defaults(run=cmd_daily)
    a = ap.parse_args()
    raise SystemExit(a.run(a))
