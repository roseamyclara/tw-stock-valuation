"""集保戶股權分散表：算出「400 張以上股東」的持股比例與月增減。

資料來源
    臺灣集中保管結算所開放資料「集保戶股權分散表」
    https://opendata.tdcc.com.tw/getOD.ashx?id=1-5
    每週五結算、隔週一公布，CSV 欄位為
        資料日期,證券代號,持股分級,人數,股數,占集保庫存數比例%

持股分級（實測 2026-09-04 全表驗證過邊界）
     1: 1-999          2: 1,000-5,000      3: 5,001-10,000
     4: 10,001-15,000  5: 15,001-20,000    6: 20,001-30,000
     7: 30,001-40,000  8: 40,001-50,000    9: 50,001-100,000
    10: 100,001-200,000                   11: 200,001-400,000
    12: 400,001-600,000                   13: 600,001-800,000
    14: 800,001-1,000,000                 15: 1,000,001 以上
    16: 差異數調整（券商庫存與集保庫存的對帳差額，不是真的股東）
    17: 合計

    一張 = 1,000 股，所以「大於 400 張」= 400,000 股以上 = 級距 12~15。
    級距 12 的下界是 400,001 股，剛好就是「大於」400 張，不含整數 400 張。

分母用級距 17 的合計（集保庫存數），跟集保自己的「占集保庫存數比例%」一致。
不是除以發行股數 —— 未存入集保的股票（例如部分實體保管）不在這份資料裡。

輸出
    docs/data/tdcc_history.json  滾動保留最近 KEEP_WEEKS 週的原始比例，供計算增減
    docs/data/tdcc.json          前端用：最新一週的比例，以及與四週前的差（百分點）
    docs/data/tdcc_weekly/<代號>.json
                                 個股面板「股權分散」圖表用：每週一列，逐週累積、保留
                                 最近 KEEP_WEEKLY 週。欄位見 WEEKLY_COLS。

逐週累積的原因
    集保開放資料只給「最新一週」，沒有整批的歷史端點，所以歷史從本程式開始收集後逐週長出來。
    最近一年可用 backfill_tdcc.py（手動 workflow）從集保網站的個股查詢頁逐檔回補。
    tdcc_history.json 先前已存的「400 張以上%」會補進對應週次（其他欄位留 null）。
"""
from __future__ import annotations

import csv
import io
import sys
from datetime import date, datetime, timedelta

from util import DATA_DIR, FetchError, log, session, write_json, read_json

URL = "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"

# 「大於 400 張」的級距
BIG_LEVELS = ("12", "13", "14", "15")
TOTAL_LEVEL = "17"

# 保留幾週的歷史。要算「四週前」至少得留 5 筆，多留一些讓漏抓一兩週也不會斷。
KEEP_WEEKS = 13
# 「上個月」定義為四週前那一週
LOOKBACK = 4

# 個股逐週檔：保留約五年
WEEKLY_DIR = DATA_DIR / "tdcc_weekly"
KEEP_WEEKLY = 260
# 每週一列；張數以 1,000 股為一張，比例分母是級距 17 合計（集保庫存數）
WEEKLY_COLS = [
    "date",      # 資料日期（集保結算日，通常是週五）
    "lots",      # 集保總張數
    "holders",   # 總股東人數（級距 17 合計的人數）
    "p400",      # 持股 400 張以上（級距 12~15）占集保庫存%
    "n400",      # 持股 400 張以上人數
    "n400_600",  # 級距 12 人數
    "n600_800",  # 級距 13 人數
    "n800_1000", # 級距 14 人數
    "n1000",     # 級距 15（1,000 張以上）人數
    "p1000",     # 級距 15 占集保庫存%
    "close",     # 資料日期當天（休市則往前最近一個交易日）收盤價，未還原權息
]


def fetch_csv(*, tries: int = 4, timeout: int = 120) -> str:
    """抓回整份 CSV（約 2.4 MB）。集保沒有流量保護，單純重試即可。"""
    last: Exception | None = None
    for attempt in range(tries):
        try:
            r = session().get(URL, timeout=timeout)
            if r.status_code == 200 and "證券代號" in r.text[:200]:
                return r.text
            last = FetchError(f"HTTP {r.status_code} / 非預期內容")
        except Exception as exc:  # noqa: BLE001 - 網路層什麼都可能丟
            last = exc
        log(f"集保資料抓取失敗（第 {attempt + 1} 次）：{last}")
    raise FetchError(f"{URL} 重試 {tries} 次仍失敗：{last}")


def parse_levels(text: str) -> tuple[str, dict[str, dict[str, tuple[int, int]]]]:
    """CSV → (資料日期 YYYY-MM-DD, {證券代號: {持股分級: (人數, 股數)}})。

    代號欄位是靠右補空白的六碼字串（"2330  "），一定要 strip。
    """
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or "證券代號" not in ",".join(header):
        raise FetchError("集保 CSV 缺表頭")

    day = ""
    levels: dict[str, dict[str, tuple[int, int]]] = {}
    for row in reader:
        if len(row) < 5:
            continue
        d, code, level, people, shares = (c.strip() for c in row[:5])
        if not code:
            continue
        if not day:
            day = d
        try:
            sh = int(float(shares))
        except ValueError:
            continue
        try:
            pp = int(float(people))
        except ValueError:
            pp = 0
        levels.setdefault(code, {})[level] = (pp, sh)
    return _fmt_day(day), levels


def ratios_of(levels: dict[str, dict[str, tuple[int, int]]]) -> dict[str, float]:
    """{代號: 400 張以上占集保庫存比例%}；合計為 0 的證券不輸出。"""
    out: dict[str, float] = {}
    for code, lv in levels.items():
        tot = lv.get(TOTAL_LEVEL, (0, 0))[1]
        if tot <= 0:
            continue
        big = sum(lv.get(k, (0, 0))[1] for k in BIG_LEVELS)
        out[code] = round(big / tot * 100, 2)
    return out


def parse(text: str) -> tuple[str, dict[str, float]]:
    """CSV → (資料日期 YYYY-MM-DD, {證券代號: 400 張以上占集保庫存比例%})。"""
    day, levels = parse_levels(text)
    out = ratios_of(levels)
    if not out:
        raise FetchError("集保 CSV 解析後沒有任何有效資料")
    return day, out


def _fmt_day(s: str) -> str:
    try:
        return datetime.strptime(s, "%Y%m%d").date().isoformat()
    except ValueError:
        return date.today().isoformat()


def merge_history(hist: dict, day: str, ratios: dict[str, float]) -> dict:
    """把這一週併進滾動歷史；同一個資料日期重跑不會重複塞。

    結構：{"dates": [舊 → 新], "r": {代號: [對應每個日期的比例, 缺值為 null]}}
    """
    dates: list[str] = list(hist.get("dates") or [])
    r: dict[str, list] = {k: list(v) for k, v in (hist.get("r") or {}).items()}

    if day in dates:
        i = dates.index(day)
    else:
        dates.append(day)
        dates.sort()
        i = dates.index(day)
        for v in r.values():
            v.insert(i, None)

    for code, vals in r.items():
        # 補齊長度，避免歷史檔曾經缺欄
        while len(vals) < len(dates):
            vals.append(None)
        vals[i] = ratios.get(code)

    for code, val in ratios.items():
        if code not in r:
            row: list = [None] * len(dates)
            row[i] = val
            r[code] = row

    # 只留最近 KEEP_WEEKS 週
    if len(dates) > KEEP_WEEKS:
        cut = len(dates) - KEEP_WEEKS
        dates = dates[cut:]
        r = {k: v[cut:] for k, v in r.items()}

    # 期間內全部沒資料的代號就丟掉（下市、改代號）
    r = {k: v for k, v in r.items() if any(x is not None for x in v)}
    return {"dates": dates, "r": r}


def build_front(hist: dict) -> dict:
    """前端用：最新比例 + 與四週前的差（百分點）。

    {"date": "2026-09-04", "base": "2026-08-07", "d": {"2330": [87.51, 0.42]}}
    沒有基期時第二個值是 null，前端顯示「—」。
    """
    dates: list[str] = hist["dates"]
    if not dates:
        return {"date": None, "base": None, "d": {}}
    last = len(dates) - 1
    bi = last - LOOKBACK
    base = dates[bi] if bi >= 0 else None

    d: dict[str, list] = {}
    for code, vals in hist["r"].items():
        cur = vals[last]
        if cur is None:
            continue
        prev = vals[bi] if bi >= 0 else None
        chg = round(cur - prev, 2) if prev is not None else None
        d[code] = [cur, chg]
    return {"date": dates[last], "base": base, "d": d}


# ---------------------------------------------------------------- 個股逐週檔

def weekly_row(day: str, lv: dict[str, tuple[int, int]], close: float | None) -> list | None:
    """一檔證券一週的股權分散摘要，欄位順序同 WEEKLY_COLS；合計為 0 回傳 None。"""
    holders, tot = lv.get(TOTAL_LEVEL, (0, 0))
    if tot <= 0:
        return None
    people = lambda k: lv.get(k, (0, 0))[0]  # noqa: E731
    shares = lambda k: lv.get(k, (0, 0))[1]  # noqa: E731
    big = sum(shares(k) for k in BIG_LEVELS)
    return [
        day,
        round(tot / 1000),
        holders,
        round(big / tot * 100, 2),
        sum(people(k) for k in BIG_LEVELS),
        people("12"), people("13"), people("14"), people("15"),
        round(shares("15") / tot * 100, 2),
        close,
    ]


def close_on(prices: dict, code: str, day: str) -> float | None:
    """prices.json 中 day 當天或之前最近一個交易日的收盤價。

    往前最多找 7 天（一週內的連假）；超出 prices.json 保留範圍就回傳 None。
    """
    dates: list[str] = prices.get("dates") or []
    series = (prices.get("p") or {}).get(code)
    if not dates or not series:
        return None
    try:
        lo = (datetime.fromisoformat(day) - timedelta(days=7)).date().isoformat()
    except ValueError:
        return None
    for i in range(min(len(dates), len(series)) - 1, -1, -1):
        d = dates[i]
        if d > day:
            continue
        if d < lo:
            return None
        if series[i] is not None:
            return series[i]
    return None


def merge_weekly(doc: dict | None, code: str, rows: list[list], *,
                 legacy: dict[str, float] | None = None,
                 prices: dict | None = None) -> dict:
    """把新的週列併進個股逐週檔。

    - 同一資料日期以新列覆蓋（重跑同一天不會多一週）。
    - legacy：{日期: 400 張以上%}，只在該週還沒有任何列時補一列，其他欄位 null；
      不會蓋掉完整列。
    - prices：收盤價缺值時，若 prices.json 涵蓋該日就補上。
    - 只留最近 KEEP_WEEKLY 週。
    """
    width = len(WEEKLY_COLS)
    by_day: dict[str, list] = {}
    for r in (doc or {}).get("w") or []:
        if r and isinstance(r[0], str):
            by_day[r[0]] = (list(r) + [None] * width)[:width]
    for day, pct in (legacy or {}).items():
        if day not in by_day and pct is not None:
            row = [None] * width
            row[0], row[3] = day, pct
            by_day[day] = row
    for r in rows:
        by_day[r[0]] = list(r)

    out = [by_day[d] for d in sorted(by_day)][-KEEP_WEEKLY:]
    if prices:
        ci = WEEKLY_COLS.index("close")
        for r in out:
            if r[ci] is None:
                r[ci] = close_on(prices, code, r[0])
    return {"c": code, "cols": WEEKLY_COLS, "w": out}


def update_weekly(day: str, levels: dict, codes: set[str], hist: dict, prices: dict) -> tuple[int, int]:
    """更新 docs/data/tdcc_weekly/；內容沒變的檔案不改寫。回傳（輸出檔數, 改寫檔數）。"""
    hist_dates: list[str] = hist.get("dates") or []
    hist_r: dict[str, list] = hist.get("r") or {}
    written = total = 0
    for code in sorted(codes):
        lv = levels.get(code)
        row = weekly_row(day, lv, close_on(prices, code, day)) if lv else None
        legacy = {d: v for d, v in zip(hist_dates, hist_r.get(code) or []) if v is not None}
        if row is None and not legacy:
            continue
        path = WEEKLY_DIR / f"{code}.json"
        old = read_json(path, None)
        new = merge_weekly(old, code, [row] if row else [], legacy=legacy, prices=prices)
        if not new["w"]:
            continue
        total += 1
        if new != old:
            write_json(path, new)
            written += 1
    return total, written


def main() -> int:
    log("抓集保戶股權分散表…")
    day, levels = parse_levels(fetch_csv())
    ratios = ratios_of(levels)
    if not ratios:
        raise FetchError("集保 CSV 解析後沒有任何有效資料")
    log(f"資料日期 {day}，解析到 {len(ratios)} 檔證券")

    # 只留我們追蹤的個股，把 ETF、權證、受益證券濾掉
    rows = read_json(DATA_DIR / "latest.json", []) or []
    codes = {r["c"] for r in rows if r.get("c")}
    if codes:
        ratios = {k: v for k, v in ratios.items() if k in codes}
    log(f"對上追蹤清單後剩 {len(ratios)} 檔")

    hist_path = DATA_DIR / "tdcc_history.json"
    hist = merge_history(read_json(hist_path, {}) or {}, day, ratios)
    write_json(hist_path, hist)

    front = build_front(hist)
    write_json(DATA_DIR / "tdcc.json", front)

    with_chg = sum(1 for v in front["d"].values() if v[1] is not None)
    log(f"歷史 {len(hist['dates'])} 週；輸出 {len(front['d'])} 檔，"
        f"其中 {with_chg} 檔有月增減（基期 {front['base'] or '尚未累積'}）")

    prices = read_json(DATA_DIR / "prices.json", {}) or {}
    total, written = update_weekly(day, levels, codes or set(ratios), hist, prices)
    log(f"個股逐週檔 {total} 檔，改寫 {written} 檔（tdcc_weekly/）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
