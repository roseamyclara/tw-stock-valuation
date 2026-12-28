"""抓集團／入股標籤要用的官方資料。沙盒與本機多半連不到官方站，請在 GitHub Actions 的「集團入股資料更新」手動執行。

    python relations_fetch.py insiders               董監持股、一成以上大股東、公司全名（每月；幾分鐘）
    python relations_fetch.py reports                iXBRL 財報的合併子公司與被投資公司（每季；下載官方整包檔）
    python relations_fetch.py holders --max-minutes 300   年報前十大股東（每年 6 月股東會後；官方站有流量限制，要分幾次）

抓完直接併進 docs/data/relations/*.json；holders 可以中斷，下次從還沒更新的公司接續。
全程單線、每次請求有間隔；被官方站限流就停下來等並放慢，不換路徑。
"""
from __future__ import annotations

import argparse
import html
import json
import multiprocessing as mp
import queue
import re
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import requests

import relations as R
from util import DATA_DIR, log, read_json

UA = "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)"
TWSE, TPEX = "https://openapi.twse.com.tw/v1/opendata/", "https://www.tpex.org.tw/openapi/v1/"
OPEN = {"L03": TWSE + "t187ap03_L", "O03": TPEX + "mopsfin_t187ap03_O", "R03": TPEX + "mopsfin_t187ap03_R",
        "L11": TWSE + "t187ap11_L", "O11": TPEX + "mopsfin_t187ap11_O", "R11": TPEX + "mopsfin_t187ap11_R"}
IXBRL_ZIP = "https://mopsov.twse.com.tw/server-java/FileDownLoad"
DOC = "https://doc.twse.com.tw/server-java/t57sb01"
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9"})


class Throttled(RuntimeError):
    pass


class Pace:
    def __init__(self, gap: float):
        self.gap, self.last = gap, 0.0

    def call(self, method: str, url: str, **kw):
        err = ""
        for a in range(4):
            if a:
                time.sleep(30 * a)
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            try:
                r = S.request(method, url, timeout=60, **kw)
                if r.status_code == 200:
                    return r
                err = f"HTTP {r.status_code}"
            except requests.RequestException as exc:
                err = str(exc)[:120]
        raise RuntimeError(err)


def text_of(b: bytes) -> str:
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("big5hkscs", "replace")


def rows_by_cap() -> list[dict]:
    rows = read_json(DATA_DIR / "latest.json", [])
    return sorted(rows, key=lambda r: (r["m"] != "esb", -(r.get("cap") or 0)))


# ---------------------------------------------------------------- 董監持股
def insiders() -> None:
    pace = Pace(5)
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp)
        (raw / "open").mkdir()
        (raw / "probe").mkdir()
        for name, url in OPEN.items():
            d = pace.call("GET", url).json()
            if len(d) < 300:
                raise RuntimeError(f"{name} 只有 {len(d)} 筆，不更新")
            (raw / ("open" if name.endswith("03") else "probe") / f"{name}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        R.pack_open(raw)


# ---------------------------------------------------------------- 財報
_FACT = re.compile(r'<ix:non(?:Numeric|Fraction) name="([^"]+)" contextRef="([^"]+)"[^>]*?(?:/>|>(.*?)</ix:non(?:Numeric|Fraction)>)', re.S)


def _tuples(doc: str, name: str) -> list[list[tuple[str, str, str]]]:
    return [[(n.split(":")[-1], c, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", v))).strip()) for n, c, v in _FACT.findall(m)]
            for m in re.findall(r'<ix:tuple name="tifrs-notes:%s"[^>]*>(.*?)</ix:tuple>\s*</tr>' % name, doc, re.S)]


def parse_report(doc: str, year: int, quarter: int) -> dict[str, list[list]]:
    """回傳 {"inv": [[投資方, 被投資公司, 持股%], ...], "sub": [...]}；比例取季底值。"""
    end = f"AsOf{year}" + {1: "0331", 2: "0630", 3: "0930", 4: "1231"}[quarter]
    out: dict[str, list[list]] = {"inv": [], "sub": []}
    for kind, table, who in (("sub", "TheConsolidatedEntities", "NameOfInvestee"),
                             ("inv", "NamesLocationsAndRelatedInformationOfInvesteesOverWhichTheCompanyExercisesSignificantInfluence", "CompanyNameOfTheInvestee")):
        prev = ""
        for facts in _tuples(doc, table):
            d: dict[str, str] = {}
            for n, c, v in facts:
                if n.startswith("PercentageOfOwnership"):
                    if kind == "inv" or c == end:
                        d.setdefault("pct", v)
                else:
                    d.setdefault(n, v)
            a = d.get("CompanyNameOfTheInvestor", "")
            prev = a = prev if a in ('"', "〃", "''", "″", "”") else a
            out[kind].append([a, d.get(who, ""), R.num(d.get("pct"))])
    return out


def report_zip(year: int, quarter: int, path: Path) -> bool:
    """下載官方「財務報表整包下載」的季檔（全市場 iXBRL），比逐檔連線省官方站的流量。"""
    params = {"step": 9, "functionName": "show_file2", "fileName": f"tifrs-{year}Q{quarter}.zip", "filePath": f"/ifrs/{year}/"}
    for a in range(3):
        time.sleep(5 + 60 * a)
        try:
            with S.get(IXBRL_ZIP, params=params, stream=True, timeout=180) as r, path.open("wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
            if zipfile.is_zipfile(path):
                return True
            log(f"  {year}Q{quarter} 不是 zip（{path.stat().st_size} bytes）")
        except requests.RequestException as exc:
            log(f"  [待重試] {year}Q{quarter}: {str(exc)[:120]}")
    return False


def pick_reports(names: list[str], need: set[str]) -> dict[str, str]:
    """每家公司挑一份財報：合併（cr）優先，沒有合併才用個別（ir）。"""
    best: dict[str, tuple[int, str]] = {}
    for n in names:
        m = re.search(r"-(cr|ir|er)\d*-(\d{4}\w*)-", n)
        if m and m[2] in need:
            rank = 0 if m[1] == "cr" else 1
            if m[2] not in best or rank < best[m[2]][0]:
                best[m[2]] = (rank, n)
    return {c: n for c, (_, n) in best.items()}


def _zip_rows(job: tuple[str, str, str, int, int]) -> tuple[str, list | None]:
    path, name, code, year, quarter = job
    with zipfile.ZipFile(path) as z:
        t = text_of(z.read(name))
    return code, R.investee_rows(parse_report(t, year, quarter)) if "<ix:non" in t else None


def report_periods(today: date) -> list[tuple[int, int]]:
    """已過申報期限的最近三季（新到舊）；興櫃只報第 2、4 季，所以要往回找。"""
    y, md = today.year, (today.month, today.day)
    n = 3 if md >= (11, 16) else 2 if md >= (8, 16) else 1 if md >= (5, 17) else 0 if md >= (4, 1) else -1
    q = y * 4 + n - 1
    return [((q - i) // 4, (q - i) % 4 + 1) for i in range(3)]


def reports(_minutes: float) -> None:
    path = R.REL_DIR / "investees.json"
    data = read_json(path, {}) or {}
    codes, n = {r["c"] for r in rows_by_cap()}, 0
    with tempfile.TemporaryDirectory() as tmp:
        for y, q in report_periods(date.today()):
            period = f"{y}Q{q}"
            need = {c for c in codes if (data.get(c) or {}).get("period", "") < period}
            file = Path(tmp) / f"{period}.zip"
            if not need or not report_zip(y, q, file):
                continue
            with zipfile.ZipFile(file) as z:
                jobs = [(str(file), name, c, y, q) for c, name in pick_reports(z.namelist(), need).items()]
            with ProcessPoolExecutor() as ex:
                for c, rows in ex.map(_zip_rows, jobs, chunksize=8):
                    if rows is not None:
                        data[c] = {"period": period, "rows": rows}
                        n += 1
            log(f"  {period}：需要 {len(need)} 家，整包裡有 {len(jobs)} 家")
            file.unlink()
    R.write(path, dict(sorted(data.items())))
    log(f"財報轉投資：本次更新 {n} 家")


# ---------------------------------------------------------------- 年報前十大股東
def _tables(b: bytes, annual: bool) -> dict:
    import pymupdf
    sq = lambda s: re.sub(r"\s+", "", s or "")
    d = pymupdf.open(stream=b, filetype="pdf")
    pages = range(len(d))
    if annual:
        ks: set[int] = set()
        for i in pages:
            t = sq(d[i].get_text())
            if t.count("...") <= 5 and re.search("前十名之股東|前十大股東|法人股東之主要股東|主要股東為法人", t):
                ks |= {i, min(i + 1, len(d) - 1)}
        pages = sorted(ks)[:16]
    return {"kind": "F04" if annual else "F17",
            "d": [{"t": [[[sq(c) for c in r] for r in x.extract()] for x in d[i].find_tables().tables], "x": d[i].get_text("text", sort=True)[:6000]} for i in pages]}


def _child(b: bytes, annual: bool, q) -> None:
    q.put(_tables(b, annual))


def tables(b: bytes, annual: bool) -> dict:
    """放在子行程解析：少數 PDF 會讓解析程式當掉，不能拖垮整輪。"""
    q = mp.Queue()
    p = mp.Process(target=_child, args=(b, annual, q))
    p.start()
    try:
        for _ in range(120):
            try:
                return q.get(timeout=1)
            except queue.Empty:
                if not p.is_alive():
                    break
        raise ValueError("PDF 解析失敗")
    finally:
        p.join(5)
        if p.is_alive():
            p.kill()


def holder_file(pace: Pace, code: str, year: int, esb: bool) -> tuple[str, bytes, bool] | None:
    t = pace.call("GET", DOC, params={"step": 1, "colorchg": 1, "co_id": code, "year": year - 1911, "mtype": "F"}).content.decode("big5", "replace")
    if ".pdf" not in t and re.search("稍後|過量|頻繁", t):
        raise Throttled()
    names = re.findall(r"readfile2?\([^)]*?(\w+\.pdf)", t) or re.findall(r"(\w+F\w+\.pdf)", t)
    for kind in (("F04",) if esb else ("F17", "F04")):
        hit = [n for n in names if n.upper().endswith(kind + ".PDF")]
        if not hit:
            continue
        t = pace.call("POST", DOC, data={"step": "9", "kind": "F", "co_id": code, "filename": hit[-1], "colorchg": "1"}).content.decode("big5", "replace")
        m = re.search(r"""href=["'](/pdf/[^"']+\.pdf)["']""", t, re.I)
        if not m:
            raise Throttled()
        b = pace.call("GET", urljoin(DOC, m[1])).content
        if b.startswith(b"%PDF"):
            return hit[-1], b, kind == "F04"
    return None


def holders(minutes: float) -> None:
    today, pace, t0 = date.today(), Pace(4), time.monotonic()
    year = today.year if today.month >= 7 else today.year - 1
    path = R.REL_DIR / "holders.json"
    data = read_json(path, {}) or {"stocks": {}, "corpOwners": {}}
    issued, n, hits = R.issued_shares(), 0, 0
    tried = data.setdefault("tried", {})
    for r in rows_by_cap():
        c = r["c"]
        if tried.get(c) == year:
            continue
        while time.monotonic() - t0 < minutes * 60:
            try:
                got = holder_file(pace, c, year, r["m"] == "esb")
            except Throttled:
                hits += 1
                pace.gap = min(20, pace.gap * 1.3)
                time.sleep(min(900, 90 * hits))
                continue
            except RuntimeError as exc:
                log(f"  [待重試] {c}: {exc}")
                break
            hits = 0
            tried[c] = year
            if got:
                try:
                    R.merge_holders(data, c, {**tables(got[1], got[2]), "file": got[0]}, issued.get(c))
                    n += 1
                except ValueError as exc:
                    log(f"  {c}: {exc}")
            break
        if time.monotonic() - t0 >= minutes * 60:
            break
    R.write(path, data)
    log(f"年報前十大股東：本次更新 {n} 家，還有 {sum(1 for r in rows_by_cap() if tried.get(r['c']) != year)} 家")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["insiders", "reports", "holders"])
    ap.add_argument("--max-minutes", type=float, default=300)
    a = ap.parse_args()
    {"insiders": lambda: insiders(), "reports": lambda: reports(a.max_minutes), "holders": lambda: holders(a.max_minutes)}[a.what]()
