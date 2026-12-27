"""策略回測的營收、獲利、合約負債條件：每一期已經公布的數字，整理成一期一個小檔。

來源（官方整批報表，數字都是報表原樣）
    月營收    mopsov.twse.com.tw  nas/t21/<市場>/t21sc03_<民國年>_<月>.csv（2013 起；2012 的單月營收取自 2013 年報表的「去年當月營收」）
    綜合損益  mopsov.twse.com.tw  ajax_t163sb04（2013 起，各季累計；淨利取歸屬於母公司業主，沒有這一欄就用本期淨利）
    合約負債  mopsfin.twse.com.tw compare/report（資產負債表「合約負債－流動」，2018 起，之前沒有這個會計科目）
歷史報表會被事後更正，查到的是更正後的數字。

輸出 docs/data/invest/cond/
    rev-<年>-<月>.json   {代號: [當月營收, 當月年增%, 累計年增%, 近 12 個月營收]}（千元）
    fin-<年>Q<季>.json   {代號: [累計淨利, 近四季淨利, 累計淨利年增%, 年增算不出來的原因, 合約負債年增%]}（千元；原因見 WHY）
    index.json           {rev: [第一期, 最後一期], fin: [...], from: {條件: 從哪一期起有數字}, ver: {檔名: 版本}, fi: [金融保險業代號]}
    哪一天起算「已經公布」由前端判斷：月營收是次月 10 日、財報是法定申報期限（遇假日順延），過了期限的隔天才用。

用法
    python conditions.py fetch --what rev|inc|con [--years 2018-2020] [--max-minutes 100]   補歷史：存進 cond_raw/，可中斷續跑
    python conditions.py build                                 把 cond_raw/ 整理成網站資料
    python conditions.py daily                                 每日更新：重查最近兩個月的營收、最近兩季的財報
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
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


# ---------------------------------------------------------------- 整理

OUT = DATA_DIR / "invest" / "cond"
WHY = ["", "轉盈", "虧損縮小", "虧損擴大", "轉虧", "去年同期沒有賺賠"]   # 前端 invest-core.js 的 NET_WHY 要一致
FINANCE = {"金融保險業", "金融業", "金融保險"}


def growth(new, old) -> float | None:
    """年增率；去年同期是 0 或負數時算不出來"""
    return round((new / old - 1) * 100, 2) if new is not None and old is not None and old > 0 else None


def net_growth(cur, prev) -> tuple[float | None, int]:
    """淨利年增率與算不出來的原因，和首頁的「淨利年增%」同一套規則"""
    if cur is None or prev is None:
        return None, 0
    if prev == 0:
        return None, 5
    if prev < 0:
        return None, 1 if cur > 0 else 2 if cur >= prev else 3
    return (None, 4) if cur < 0 else (growth(cur, prev), 0)


def rev_rows(doc: dict[str, list], monthly) -> dict[str, list]:
    """monthly(代號) → 含當月的近 12 個月單月營收"""
    out = {}
    for c, (rev, ly, _cum, cumly, yoy, cumyoy) in doc.items():
        if rev is None:
            continue
        m = monthly(c)
        ttm = sum(m) if len(m) == 12 and all(v is not None for v in m) else None
        # 年增率照報表寫的；去年同期是 0 或負數時報表的百分比沒有意義
        out[c] = [round(rev), round(yoy, 2) if yoy is not None and ly and ly > 0 else None,
                  round(cumyoy, 2) if cumyoy is not None and cumly and cumly > 0 else None,
                  round(ttm) if ttm and ttm > 0 else None]
    return out


def fin_rows(q: int, cur: dict, prev: dict, year: dict, con: dict, con_prev: dict) -> dict[str, list]:
    """cur、prev、year：{代號: 累計淨利}，分別是這一季、去年同季、去年全年；con：{代號: 合約負債－流動}"""
    out = {}
    for c in cur.keys() | con.keys():
        a, b, y = cur.get(c), prev.get(c), year.get(c)
        ttm = a if q == 4 else None if None in (a, b, y) else a + y - b
        g, why = net_growth(a, b)
        row = [a, ttm, g, why, growth(con.get(c), con_prev.get(c))]
        row = [round(v) if i in (0, 1) and v is not None else v for i, v in enumerate(row)]
        if any(v for v in row):
            out[c] = row
    return out


def net_of(doc: dict[str, list]) -> dict[str, float]:
    return {c: n for c, r in doc.items() if (n := r[0] if r[0] is not None else r[1]) is not None}


def contract_from_site(period: str) -> dict[str, float]:
    """2024 起的合約負債，用個股頁同一份資料"""
    out = {}
    for p in O.OUT_DIR.glob("[0-9]*.json"):
        v = ((read_json(p) or {}).get("periods") or {}).get(period) or {}
        if v.get("contractCurrent") is not None:
            out[p.stem] = v["contractCurrent"]
    return out


def dump(name: str, rows: dict[str, list], codes: set[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    body = json.dumps({c: rows[c] for c in sorted(rows) if c in codes}, separators=(",", ":"))
    (OUT / f"{name}.json").write_text(body + "\n")


def write_index() -> None:
    files = sorted(p.stem for p in OUT.glob("*-*.json"))
    rev, fin = [[f[4:] for f in files if f.startswith(k)] for k in ("rev-", "fin-")]
    first = lambda kind, periods, i: next((f for f in periods if sum(r[i] is not None for r in read_json(OUT / f"{kind}-{f}.json").values()) >= 300), None)
    start = {"ps": first("rev", rev, 3), "ry": first("rev", rev, 1), "cy": first("rev", rev, 2),
             "pe": first("fin", fin, 1), "ny": first("fin", fin, 2), "dy": first("fin", fin, 4)}
    ver = {f: hashlib.sha256((OUT / f"{f}.json").read_bytes()).hexdigest()[:8] for f in files}
    fi = sorted(r["c"] for r in read_json(DATA_DIR / "latest.json", []) if r.get("i") in FINANCE)
    (OUT / "index.json").write_text(json.dumps({"rev": [rev[0], rev[-1]], "fin": [fin[0], fin[-1]], "from": start, "fi": fi, "ver": ver},
                                               separators=(",", ":")) + "\n")
    log(f"條件資料：營收 {rev[0]}–{rev[-1]}、財報 {fin[0]}–{fin[-1]}、各條件起點 {start}，"
        f"共 {sum(p.stat().st_size for p in OUT.glob('*.json')) / 1e6:.1f} MB")


def back(y: int, m: int, k: int) -> str:
    n = y * 12 + m - 1 - k
    return f"{n // 12}-{n % 12 + 1:02d}"


def cmd_build(_args) -> int:
    codes = K.site_codes()
    names = sorted(p.name[:-8] for p in RAW.glob("*-*.json.gz"))
    rev = {n[4:]: load(n) for n in names if n.startswith("rev-")}
    single = {ym: {c: r[0] for c, r in d.items()} for ym, d in rev.items()}
    for ym, d in rev.items():
        if ym[:4] == "2013":     # 2012 的單月營收只有這裡有
            single[f"2012{ym[4:]}"] = {c: r[1] for c, r in d.items()}
    for ym, d in rev.items():
        y, m = map(int, ym.split("-"))
        dump(f"rev-{ym}", rev_rows(d, lambda c: [single.get(back(y, m, k), {}).get(c) for k in range(12)]), codes)
    net = {n[4:]: net_of(load(n)) for n in names if n.startswith("inc-")}
    con = {n[4:]: load(n)["s"] for n in names if n.startswith("con-")}
    for p in net:
        if p >= "2024":
            con[p] = contract_from_site(p)
    for p, cur in net.items():
        y, q = int(p[:4]), int(p[5])
        dump(f"fin-{p}", fin_rows(q, cur, net.get(f"{y - 1}Q{q}", {}), net.get(f"{y - 1}Q4", {}),
                                  con.get(p, {}), con.get(f"{y - 1}Q{q}", {})), codes)
    write_index()
    return 0


def cmd_daily(_args) -> int:
    today, codes = K.now_taipei().date(), K.site_codes()
    read = lambda n: read_json(OUT / f"{n}.json") or {}
    c = Client(tries=3)
    try:
        for k in (2, 1):       # 先更正上上個月，再算上個月的近 12 個月
            y, m = map(int, back(today.year, today.month, k).split("-"))
            old = read(f"rev-{y}-{m:02d}")
            try:
                doc = revenue_month(c, y, m)
            except (K.Blocked, K.Unexpected) as exc:
                log(f"月營收 {y}-{m:02d}：{exc}，下次再查")
                continue
            if len(doc) < len(old) * 0.9:
                log(f"月營收 {y}-{m:02d} 只有 {len(doc)} 檔，比原本的 {len(old)} 檔少，不採用")
                continue
            before = [read(f"rev-{back(y, m, i)}") for i in range(1, 12)]
            dump(f"rev-{y}-{m:02d}", rev_rows(doc, lambda x: [doc[x][0]] + [(b.get(x) or [None])[0] for b in before]), codes)
            log(f"月營收 {y}-{m:02d}：{len(doc)} 檔")
        done = [(y, q) for y in (today.year - 1, today.year) for q in (1, 2, 3, 4) if date(y, q * 3, 28) < today][-2:]
        for y, q in done:
            old = read(f"fin-{y}Q{q}")
            try:
                cur = net_of(income_quarter(c, y, q))
            except (K.Blocked, K.Unexpected) as exc:
                log(f"財報 {y}Q{q}：{exc}，下次再查")
                continue
            if len(cur) < len(old) * 0.9:
                log(f"財報 {y}Q{q} 只有 {len(cur)} 檔，比原本的 {len(old)} 檔少，不採用")
                continue
            if not cur:
                continue
            net = lambda n: {x: r[0] for x, r in read(n).items() if r[0] is not None}
            dump(f"fin-{y}Q{q}", fin_rows(q, cur, net(f"fin-{y - 1}Q{q}"), net(f"fin-{y - 1}Q4"),
                                          contract_from_site(f"{y}Q{q}"), contract_from_site(f"{y - 1}Q{q}")), codes)
            log(f"財報 {y}Q{q}：{len(cur)} 檔")
    finally:
        c.close()
    write_index()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--what", choices=("rev", "inc", "con"), required=True)
    f.add_argument("--years", default=f"2013-{date.today().year}")
    f.add_argument("--max-minutes", type=float, default=100)
    f.set_defaults(run=cmd_fetch)
    sub.add_parser("build").set_defaults(run=cmd_build)
    sub.add_parser("daily").set_defaults(run=cmd_daily)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
