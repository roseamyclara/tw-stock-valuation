"""美股 ETF 原始資料：全部取自政府或交易所公開檔，不抓任何禁止程式下載的網站。

    名單    Nasdaq Trader Symbol Directory（nasdaqtraded.txt，ETF=Y）
    對照    SEC company_tickers_mf.json（代號 → series／class）
    收盤價  SEC Fails-to-Deliver 檔的 PRICE 欄（前一個交易日收盤價；有交割失敗的日子才有列）
    持股    SEC Form N-PORT 季資料集
    月報酬  N-PORT 申報的每月總報酬（淨值、含配息）
    費用率、投資策略  SEC 公開說明書 Risk/Return 資料集

用法：python us_etf_raw.py <ftd|nport|rr> 輸出目錄 [--from 2009]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import time
import zipfile
from collections import defaultdict
from pathlib import Path

import requests

SEC = "https://www.sec.gov"
HEAD = {"User-Agent": os.environ.get("SEC_CONTACT") or "tw-stock-valuation github actions"}
DIRECTORY = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt"
csv.field_size_limit(1 << 30)


def get(url: str, tries: int = 4) -> requests.Response:
    url = SEC + url if url.startswith("/") else url
    for i in range(tries):
        try:
            r = requests.get(url, headers=HEAD, timeout=300)
            if r.status_code == 200:
                time.sleep(0.15)
                return r
            err = f"HTTP {r.status_code}"
        except requests.RequestException as exc:
            err = str(exc)[:120]
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url}：{err}")


def universe() -> dict[str, dict]:
    """代號 → {n 名稱, x 掛牌交易所, s series, k class, cik}。"""
    out = {}
    for r in csv.DictReader(io.StringIO(get(DIRECTORY).text), delimiter="|"):
        if r.get("ETF") == "Y" and r.get("Test Issue") == "N" and r.get("Nasdaq Traded") == "Y":
            out[r["Symbol"]] = {"n": r["Security Name"].strip(), "x": r["Listing Exchange"]}
    for cik, series, cls, sym in get("/files/company_tickers_mf.json").json()["data"]:
        if sym in out:
            out[sym].update(s=series, k=cls, cik=int(cik))
    return out


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    with gzip.GzipFile(path, "wb", mtime=0) as f:
        f.write(data)
    print(path.name, len(data) // 1024, "KB")


def ftd(out: Path, since: int) -> None:
    uni = universe()
    dump(out / "universe.json.gz", uni)
    page = get("/data-research/sec-markets-data/fails-deliver-data").text
    files = sorted(set(re.findall(r'href="([^"]+cnsfails(\d{6})([ab]?)\.zip)"', page)),
                   key=lambda x: (x[1], x[2]), reverse=True)
    files = [f for f in files if int(f[1][:4]) >= since]
    cusips: set[str] = set()
    years = defaultdict(list)
    for i, (url, ym, half) in enumerate(files):
        z = zipfile.ZipFile(io.BytesIO(get(url).content))
        text = z.read(z.namelist()[0]).decode("latin1")
        for line in text.splitlines()[1:]:
            p = line.split("|")
            if len(p) < 6 or not p[0].isdigit():
                continue
            day, cusip, sym, price = p[0], p[1], p[2].strip(), p[-1].strip()
            if i < 30 and sym in uni:      # 近十五個月的 CUSIP 視為現行證券
                cusips.add(cusip)
            if (sym in uni or cusip in cusips) and price not in ("", "."):
                years[day[:4]].append(f"{day}|{cusip}|{sym}|{price}|{p[4][:30]}")
        if i % 40 == 0:
            print(ym + half, len(cusips), flush=True)
    for y, rows in years.items():
        rows.sort()
        with gzip.GzipFile(out / f"ftd_{y}.txt.gz", "wb", mtime=0) as f:
            f.write("\n".join(rows).encode())
        print(y, len(rows))


def rows(z: zipfile.ZipFile, name: str):
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf8", errors="replace"), delimiter="\t")


def iso(d: str) -> str:
    """31-MAY-2026 → 2026-05-31"""
    day, mon, year = d.split("-")
    m = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split().index(mon) + 1
    return f"{year}-{m:02d}-{int(day):02d}"


def download(url: str) -> zipfile.ZipFile:
    path = Path("/tmp") / url.rsplit("/", 1)[1]
    with requests.get(SEC + url, headers=HEAD, timeout=600, stream=True) as r:
        r.raise_for_status()
        with path.open("wb") as f:
            for c in r.iter_content(1 << 20):
                f.write(c)
    return zipfile.ZipFile(path)


def nport(out: Path, since: int) -> None:
    uni = universe()
    series = {u["s"] for u in uni.values() if "s" in u}
    classes = {u["k"]: t for t, u in uni.items() if "k" in u}
    page = get("/data-research/sec-markets-data/form-n-port-data-sets").text
    files = sorted(set(re.findall(r'href="([^"]+/(\d{4}q\d)_nport\.zip)"', page)), key=lambda x: x[1], reverse=True)
    returns: dict[str, dict[str, float]] = defaultdict(dict)
    for i, (url, q) in enumerate(files):
        if int(q[:4]) < since:
            continue
        z = download(url)
        dates = {r["ACCESSION_NUMBER"]: iso(r["REPORT_DATE"]) for r in rows(z, "SUBMISSION.tsv")}
        for r in rows(z, "MONTHLY_TOTAL_RETURN.tsv"):
            t = classes.get(r["CLASS_ID"])
            d = dates.get(r["ACCESSION_NUMBER"])
            if not (t and d):
                continue
            y, m = int(d[:4]), int(d[5:7])
            for back, key in ((2, "1"), (1, "2"), (0, "3")):
                v = r["MONTHLY_TOTAL_RETURN" + key]
                if v in ("", "N/A"):
                    continue
                n = y * 12 + m - 1 - back
                returns[t].setdefault(f"{n // 12}-{n % 12 + 1:02d}", float(v))
        print(q, len(dates), len(returns), flush=True)
        if i == 0:
            funds = {}
            for r in rows(z, "FUND_REPORTED_INFO.tsv"):
                s = r["SERIES_ID"]
                if s in series:
                    a = r["ACCESSION_NUMBER"]
                    if s not in funds or dates[a] > funds[s]["d"]:
                        funds[s] = {"a": a, "d": dates[a], "net": float(r["NET_ASSETS"] or 0), "h": []}
            acc = {f["a"]: s for s, f in funds.items()}
            keep = defaultdict(list)
            agg = defaultdict(lambda: {"n": 0, "cat": defaultdict(float), "cty": defaultdict(float)})
            for r in rows(z, "FUND_REPORTED_HOLDING.tsv"):
                s = acc.get(r["ACCESSION_NUMBER"])
                if not s:
                    continue
                w = float(r["PERCENTAGE"] or 0)
                g = agg[s]
                g["n"] += 1
                g["cat"][r["ASSET_CAT"] or r["OTHER_ASSET"] or "?"] += w
                g["cty"][r["INVESTMENT_COUNTRY"] or "?"] += w
                keep[s].append((abs(w), w, r["HOLDING_ID"], r["ISSUER_NAME"], r["ISSUER_TITLE"],
                                r["ISSUER_CUSIP"], r["ASSET_CAT"] or r["OTHER_ASSET"], r["INVESTMENT_COUNTRY"],
                                r["PAYOFF_PROFILE"], r["DERIVATIVE_CAT"]))
                if len(keep[s]) > 400:
                    keep[s].sort(reverse=True)
                    del keep[s][40:]
            want = {}
            for s, hs in keep.items():
                hs.sort(reverse=True)
                for h in hs[:40]:
                    row = {"w": round(h[1], 4), "n": h[3], "t": h[4], "c": h[5], "cat": h[6], "cty": h[7]}
                    if h[8] and h[8] != "Long":
                        row["pf"] = h[8]
                    if h[9]:
                        row["dv"] = h[9]
                    want[h[2]] = row
                    funds[s]["h"].append(row)
            for r in rows(z, "IDENTIFIERS.tsv"):
                row = want.get(r["HOLDING_ID"])
                if row is not None:
                    if r["IDENTIFIER_ISIN"]:
                        row["isin"] = r["IDENTIFIER_ISIN"]
                    if r["IDENTIFIER_TICKER"]:
                        row["tk"] = r["IDENTIFIER_TICKER"]
            for s, g in agg.items():
                funds[s]["n"] = g["n"]
                funds[s]["cat"] = {k: round(v, 2) for k, v in g["cat"].items() if abs(v) >= 0.5}
                funds[s]["cty"] = {k: round(v, 2) for k, v in sorted(g["cty"].items(), key=lambda x: -x[1])[:12] if abs(v) >= 0.5}
            dump(out / "holdings.json.gz", funds)
        os.remove(z.filename)
    dump(out / "returns.json.gz", returns)


def rr(out: Path, since: int) -> None:
    uni = universe()
    series = {u["s"] for u in uni.values() if "s" in u}
    page = get("/data-research/sec-markets-data/mutual-fund-prospectus-riskreturn-summary-data-sets").text
    files = sorted(set(re.findall(r'href="([^"]+/(\d{4}(?:q\d|-\d\d))_rr1\.zip)"', page)),
                   key=lambda x: x[1].replace("q1", "-03x").replace("q2", "-06x").replace("q3", "-09x").replace("q4", "-12x"), reverse=True)[:8]
    print([f[1] for f in files])
    facts: dict[str, dict] = defaultdict(dict)
    nums = {"NetExpensesOverAssets": "net", "ExpensesOverAssets": "exp"}
    txts = {"StrategyNarrativeTextBlock": "st", "ObjectivePrimaryTextBlock": "ob", "PerfInceptionDate": "inc"}
    for url, q in files:
        z = download(url)
        filed = {r["adsh"]: r["filed"] for r in rows(z, "sub.tsv")}
        for r in rows(z, "num.tsv"):
            k = nums.get(r["tag"])
            if k and r["series"] in series and r["value"]:
                f = facts[r["series"]]
                cls = r["class"]
                f.setdefault(k, {}).setdefault(cls, [float(r["value"]), filed.get(r["adsh"], "")])
        for r in rows(z, "txt.tsv"):
            k = txts.get(r["tag"])
            if k and r["series"] in series and r["value"]:
                f = facts[r["series"]]
                if k not in f:
                    f[k] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&#\d+;|&nbsp;", " ", r["value"])).strip()[:2600]
                    f.setdefault("fd", filed.get(r["adsh"], ""))
        print(q, len(facts), flush=True)
        os.remove(z.filename)
    dump(out / "prospectus.json.gz", facts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["ftd", "nport", "rr"])
    ap.add_argument("out", type=Path)
    ap.add_argument("--from", dest="since", type=int, default=2009)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    {"ftd": ftd, "nport": nport, "rr": rr}[a.what](a.out, a.since)
    sys.exit(0)
