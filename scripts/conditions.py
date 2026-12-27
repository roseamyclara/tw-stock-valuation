"""策略回測的營收、獲利、合約負債條件：每一期已經公布的數字，整理成一期一個小檔。

來源（官方整批報表，數字都是報表原樣）
    月營收    mopsov.twse.com.tw  nas/t21/<市場>/t21sc03_<民國年>_<月>.csv（2013 起；2012 的單月營收取自 2013 年報表的「去年當月營收」）
    綜合損益  mopsov.twse.com.tw  ajax_t163sb04（2013 起，各季累計；淨利取歸屬於母公司業主，沒有這一欄就用本期淨利）
    合約負債  mopsfin.twse.com.tw compare/report（資產負債表「合約負債－流動」，2018 起，之前沒有這個會計科目）
歷史報表會被事後更正，查到的是更正後的數字。

用法
    python conditions.py fetch --what rev|inc|con [--years 2018-2020] [--max-minutes 100]   補歷史：存進 cond_raw/，可中斷續跑
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import build_operating_leads as O
import kline as K
from build_profit_growth import Rows
from util import DATA_DIR, ROOT, log, num, read_json

RAW = ROOT / "cond_raw"
KINDS = ("sii", "otc", "rotc")
REV_URL = "https://mopsov.twse.com.tw/nas/t21/{k}/t21sc03_{y}_{m}.csv"
INC_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb04"
K.DELAY.setdefault("mopsov.twse.com.tw", 3.0)

REV_COLS = {"rev": "營業收入-當月營收", "ly": "營業收入-去年當月營收", "yoy": "營業收入-去年同月增減(%)",
            "cum": "累計營業收入-當月累計營收", "cumly": "累計營業收入-去年累計營收", "cumyoy": "累計營業收入-前期比較增減(%)"}


# ---------------------------------------------------------------- 解析

def parse_revenue(text: str, y: int, m: int) -> dict[str, list]:
    """月營收 CSV → {代號: [當月, 去年當月, 累計, 去年累計, 當月年增%, 累計年增%]}（千元）"""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows or not set(REV_COLS.values()) <= set(rows[0]):
        raise K.Unexpected(f"月營收 {y}-{m:02d} 欄位不符")
    out = {}
    for r in rows:
        if r.get("資料年月") != f"{y - 1911}/{m}":
            raise K.Unexpected(f"月營收年月不符：要 {y - 1911}/{m}，回 {r.get('資料年月')}")
        code = str(r.get("公司代號") or "").strip()
        if K.is_stock(code):
            v = {k: num(r[c]) for k, c in REV_COLS.items()}
            out[code] = [v[k] for k in ("rev", "ly", "cum", "cumly", "yoy", "cumyoy")]
    return out


def parse_income(html: str, y: int, q: int) -> dict[str, list]:
    """綜合損益彙總表 → {代號: [母公司業主淨利, 本期淨利, 基本每股盈餘, 營業收入]}（千元，年初到當季累計）"""
    if "查詢無資料" in html:
        return {}
    if not re.search("新[台臺]幣仟元", html):
        raise K.Unexpected(f"損益表 {y}Q{q}：看不懂的回應 {re.sub('<[^>]+>|\\s', '', html)[:60]!r}")
    if not re.search("第[%s]季" % "一二三四"[q - 1], html):
        raise K.Unexpected(f"損益表季別不符：要 {y}Q{q}")
    p = Rows()
    p.feed(html)
    head: list[str] = []
    out: dict[str, list] = {}
    for row in p.rows:
        if row and re.sub(r"\s", "", row[0]) == "公司代號":
            head = [re.sub(r"\s", "", h) for h in row]
            continue
        if not head or not row or not K.is_stock(row[0].strip()):
            continue
        if len(row) != len(head):
            raise K.Unexpected(f"損益表 {y}Q{q} 欄數不符")
        rec: list = [None, None, None, None]
        for h, v in zip(head, row):
            if h.startswith("淨利") and "歸屬於母公司業主" in h:
                rec[0] = num(v)
            elif re.fullmatch(r"本期(?:稅後)?淨利（淨損）", h):
                rec[1] = num(v)
            elif h.startswith("基本每股盈餘"):
                rec[2] = num(v)
            elif h in ("營業收入", "收入"):
                rec[3] = num(v)
        out[row[0].strip()] = rec
    if not out:
        raise K.Unexpected(f"損益表 {y}Q{q} 沒有任何公司")
    return out


# ---------------------------------------------------------------- 下載

class Client(K.Client):
    def post(self, url: str, data: dict, parse):
        session = self.s
        self.s = SimpleNamespace(get=lambda u: session.post(u, data=data))  # 節流、重試、限流判斷都沿用 get
        try:
            return self.get(url, parse)
        finally:
            self.s = session


def revenue_month(c: K.Client, y: int, m: int) -> dict[str, list]:
    out: dict[str, list] = {}
    for k in reversed(KINDS):
        out.update(c.get(REV_URL.format(k=k, y=y - 1911, m=m), lambda t: parse_revenue(t, y, m)))
    return out


def income_quarter(c: Client, y: int, q: int) -> dict[str, list]:
    out: dict[str, list] = {}
    for k in reversed(KINDS):
        out.update(c.post(INC_URL, {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "isQuery": "Y",
                                    "TYPEK": k, "year": str(y - 1911), "season": f"{q:02d}"}, lambda t: parse_income(t, y, q)))
    return out


def save(name: str, doc) -> None:
    RAW.mkdir(exist_ok=True)
    (RAW / f"{name}.json.gz").write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), mtime=0))


def load(name: str):
    p = RAW / f"{name}.json.gz"
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else None


def cmd_fetch(args) -> int:
    a, b = (int(x) for x in args.years.split("-"))
    today = date.today()
    stop = time.monotonic() + args.max_minutes * 60
    late = lambda: time.monotonic() > stop
    if args.what == "con":
        meta = {r["c"]: r for r in read_json(DATA_DIR / "latest.json", [])}
        http = O.Http()
        metric = O.discover_metric_codes(http)["balance_sheet"]
        for y in range(a, b + 1):
            for q in (4, 2, 3, 1):   # 興櫃只有 Q2、Q4，先補這兩季
                name = f"con-{y}Q{q}"
                doc = load(name) or {"done": [], "s": {}}
                todo = [c for c in sorted(meta) if c not in set(doc["done"])]
                fails = 0
                for batch in O.chunks(todo, O.BATCH_SIZE):
                    if late():
                        break
                    try:
                        got = O.fetch_balance_sheet(http, f"{y}Q{q}", batch, meta, metric)
                        fails = 0
                    except Exception as exc:  # noqa: BLE001
                        log(f"  {name} {batch[0]}：{exc!r:.160}")
                        fails += 1
                        if fails >= 5:
                            break
                        continue
                    for c, r in got.items():
                        if r["contractCurrent"] is not None:
                            doc["s"][c] = r["contractCurrent"]
                    doc["done"] += batch
                save(name, doc)
                log(f"{name}：查過 {len(doc['done'])} 檔，有數字 {len(doc['s'])} 檔")
                if late():
                    return 0
        return 0
    c = Client()
    try:
        for y in range(b, a - 1, -1):
            for n in range(12 if args.what == "rev" else 4, 0, -1):
                name = f"rev-{y}-{n:02d}" if args.what == "rev" else f"inc-{y}Q{n}"
                if (y, n) >= ((today.year, today.month) if args.what == "rev" else (today.year, 4)) or load(name) is not None:
                    continue
                if late():
                    return 0
                try:
                    doc = revenue_month(c, y, n) if args.what == "rev" else income_quarter(c, y, n)
                except (K.Blocked, K.Unexpected) as exc:
                    log(f"  {name} {exc}")
                    continue
                save(name, doc)
                log(f"{name}：{len(doc)} 檔")
    finally:
        c.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--what", choices=("rev", "inc", "con"), required=True)
    f.add_argument("--years", default=f"2013-{date.today().year}")
    f.add_argument("--max-minutes", type=float, default=100)
    f.set_defaults(run=cmd_fetch)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
