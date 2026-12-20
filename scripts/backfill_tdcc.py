"""從集保網站的個股查詢頁補「股權分散」的歷史週次（手動執行，GitHub Actions 上跑）。

為什麼要另外補
    集保開放資料（build_tdcc.py 用的那份）只給最新一週。集保網站的
    「集保戶股權分散表查詢」頁可以查最近約一年（約 52 週），但一次只能查一檔、一週，
    沒有正式的歷史 API。所以這支程式逐檔、逐週查詢，結果併進
    docs/data/tdcc_weekly/<代號>.json，格式與 build_tdcc.py 完全相同。

查詢頁
    https://www.tdcc.com.tw/portal/zh/smWeb/qryStock
    GET 取得表單：隱藏欄位 SYNCHRONIZER_TOKEN（每次載入都換）、SYNCHRONIZER_URI、
    method=submit、firDate（最新資料日），以及 <select id="scaDate"> 列出可查的週次。
    POST 同一網址：scaDate=YYYYMMDD、sqlMethod=StockNo、stockNo=代號。
    結果在 <table class="table">：序、持股/單位數分級、人數、股數/單位數、占集保庫存數比例%。
    （欄位名稱取自公開的教學文章；這個工作環境連不到集保，第一次正式執行前請先小量試跑。）

對集保友善的做法
    - 一般的 HTTP 請求（Scrapling 的 FetcherSession，關掉瀏覽器指紋模擬與偽裝標頭），
      不用任何繞過防護的功能。
    - 一次一個請求，請求之間固定間隔（預設 2.5 秒），有時間上限，到時間就收工。
    - 已有完整資料的週次不重查；中斷後再跑會從缺的地方接著補。
    - 碰到驗證碼、流量限制（HTTP 403/429/503）或看不懂的頁面，立刻停止並回報，不重試、不繞過。

兩個步驟
    fetch：查詢並把結果寫進暫存檔（預設 backfill_out/tdcc_rows.json），不動 docs/。
    apply：把暫存檔併進 docs/data/tdcc_weekly/。workflow 在 commit 前才做這步，
           推送衝突時可以 reset 到最新 main 再重新 apply，不會蓋掉每日更新新增的週次。

    python backfill_tdcc.py fetch --codes "6945 6696" --industry 生技醫療業 --weeks 52
    python backfill_tdcc.py apply
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import build_tdcc as B
from util import DATA_DIR, ROOT, UA, log, read_json, write_json

URL = "https://www.tdcc.com.tw/portal/zh/smWeb/qryStock"
CACHE = ROOT / "backfill_out" / "tdcc_rows.json"

# 只要出現這些字樣，就當成被擋（驗證碼、機器人檢查、流量保護），立刻停止。
BLOCK_MARKERS = (
    "captcha", "驗證碼", "recaptcha", "hcaptcha", "turnstile", "cf-chl",
    "just a moment", "attention required", "access denied", "request rejected",
    "因為安全性考量", "請求過於頻繁", "too many requests",
)
NO_DATA_MARKERS = ("查無此資料", "查無資料")


class Blocked(RuntimeError):
    """集保回了驗證碼、流量限制或看不懂的頁面。不重試，停下來回報。"""


# ---------------------------------------------------------------- 頁面解析

def _num(s: str) -> int:
    s = re.sub(r"[^\d.\-]", "", s or "")
    return int(float(s)) if s else 0


def parse_form(page) -> dict:
    """從查詢頁取出隱藏欄位與可查週次（新 → 舊，YYYYMMDD）。"""
    def val(name: str) -> str:
        return (page.css(f'input[name="{name}"]::attr(value)').get() or "").strip()

    dates = [d.strip() for d in page.css("select#scaDate option::attr(value)").getall()
             if re.fullmatch(r"\d{8}", (d or "").strip())]
    selected = (page.css("select#scaDate option[selected]::attr(value)").get() or "").strip()
    return {
        "token": val("SYNCHRONIZER_TOKEN"),
        "uri": val("SYNCHRONIZER_URI") or "/portal/zh/smWeb/qryStock",
        "firDate": val("firDate"),
        "dates": dates,
        "selected": selected,
    }


def parse_table(page) -> dict[str, tuple[int, int]]:
    """結果表 → {持股分級: (人數, 股數)}，分級代號與開放資料相同（1~15、16 差異數調整、17 合計）。"""
    levels: dict[str, tuple[int, int]] = {}
    for tr in page.css("table.table tbody tr") or page.css("table.table tr"):
        cells = [" ".join(t.strip() for t in td.css("::text").getall()).strip()
                 for td in tr.css("td")]
        if len(cells) < 4:
            continue
        seq, label, people, shares = cells[0], cells[1], cells[2], cells[3]
        compact = re.sub(r"\s", "", label + seq)
        if "差異數" in compact:
            lv = "16"
        elif "合計" in compact:
            lv = "17"
        elif re.fullmatch(r"\d{1,2}", seq.strip()):
            lv = str(int(seq))
        else:
            continue
        levels[lv] = (_num(people), _num(shares))
    return levels


def check_page(status: int, text: str) -> None:
    low = (text or "").lower()
    if status in (403, 429, 503):
        raise Blocked(f"HTTP {status}")
    for m in BLOCK_MARKERS:
        if m in low:
            raise Blocked(f"頁面出現「{m}」")
    if status != 200:
        raise Blocked(f"HTTP {status}")


# ---------------------------------------------------------------- 查詢

class Client:
    """一個查詢工作階段：保留 cookie，沿用每次回應裡的新 token。"""

    def __init__(self, delay: float):
        from scrapling.fetchers import FetcherSession  # 只有 fetch 需要，apply 不必安裝

        self.delay = delay
        self._fs = FetcherSession(
            impersonate=None,          # 不模擬瀏覽器 TLS 指紋
            stealthy_headers=False,    # 不產生偽裝標頭
            headers={"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9"},
            timeout=40,
            retries=2,
            retry_delay=10,
        )
        self.s = self._fs.__enter__()
        self.form: dict = {}
        self.requests = 0
        self._last = 0.0

    def close(self) -> None:
        self._fs.__exit__(None, None, None)

    def _wait(self) -> None:
        gap = self.delay - (time.monotonic() - self._last)
        if gap > 0:
            time.sleep(gap)
        self._last = time.monotonic()
        self.requests += 1

    def load(self) -> dict:
        self._wait()
        page = self.s.get(URL)
        check_page(page.status, page.html_content)
        form = parse_form(page)
        if not form["token"] or not form["dates"]:
            raise Blocked("查詢頁沒有表單（token 或週次清單不見了）")
        self.form = form
        return form

    def query(self, code: str, day: str) -> dict[str, tuple[int, int]] | None:
        """查一檔一週。查無資料回傳 None。"""
        if not self.form.get("token"):
            self.load()
        data = {
            "SYNCHRONIZER_TOKEN": self.form["token"],
            "SYNCHRONIZER_URI": self.form["uri"],
            "method": "submit",
            "firDate": self.form["firDate"] or self.form["dates"][0],
            "scaDate": day,
            "sqlMethod": "StockNo",
            "stockNo": code,
            "stockName": "",
        }
        self._wait()
        page = self.s.post(URL, data=data, headers={"Referer": URL})
        text = page.html_content
        check_page(page.status, text)
        nxt = parse_form(page)
        # 下一次用回應裡的新 token；沒有就重新載入頁面
        self.form = {**self.form, **{k: v for k, v in nxt.items() if v}} if nxt["token"] else {}
        if nxt["selected"] and nxt["selected"] != day:
            raise Blocked(f"回應的資料日期 {nxt['selected']} 不是查詢的 {day}")
        levels = parse_table(page)
        if not levels:
            if any(m in text for m in NO_DATA_MARKERS):
                return None
            raise Blocked("回應裡找不到結果表")
        if levels.get("17", (0, 0))[1] <= 0:
            raise Blocked("結果表缺合計列")
        return levels


# ---------------------------------------------------------------- 清單與待補週次

def pick_codes(codes: str, industry: str) -> list[str]:
    """指定代號在前（照輸入順序），再接產業清單（依市值大到小）。"""
    rows = read_json(DATA_DIR / "latest.json", []) or []
    out: list[str] = []
    for c in re.split(r"[\s,，、]+", codes or ""):
        if c and c not in out:
            out.append(c)
    wanted = {s.strip() for s in re.split(r"[,，、]", industry or "") if s.strip()}
    if wanted:
        picked = [r for r in rows if r.get("i") in wanted and r.get("c")]
        picked.sort(key=lambda r: -(r.get("cap") or 0))
        for r in picked:
            if r["c"] not in out:
                out.append(r["c"])
    return out


def full_days(code: str) -> set[str]:
    """逐週檔裡已經有完整資料（總張數不是 null）的日期。"""
    doc = read_json(B.WEEKLY_DIR / f"{code}.json", None) or {}
    li = B.WEEKLY_COLS.index("lots")
    return {r[0] for r in doc.get("w") or [] if r and len(r) > li and r[li] is not None}


def known_days(code: str) -> set[str]:
    """逐週檔裡有任何一列（含只有 400 張%的舊歷史）的日期：這些週集保一定有資料。"""
    doc = read_json(B.WEEKLY_DIR / f"{code}.json", None) or {}
    return {r[0] for r in doc.get("w") or [] if r}


def iso(d: str) -> str:
    return datetime.strptime(d, "%Y%m%d").date().isoformat()


# ---------------------------------------------------------------- fetch / apply

def fetch(args) -> int:
    codes = pick_codes(args.codes, args.industry)
    if not codes:
        log("沒有要補的代號")
        return 0
    cache = read_json(CACHE, {}) or {}
    rows_by_code: dict[str, list] = cache.get("rows") or {}
    empty: dict[str, list] = cache.get("empty") or {}
    deadline = time.monotonic() + args.max_minutes * 60

    client = Client(args.delay)
    status = "done"
    note = ""
    done_codes = 0
    new_weeks = 0
    try:
        form = client.load()
        days = form["dates"][: args.weeks]
        log(f"集保可查 {len(form['dates'])} 週，這次補最近 {len(days)} 週"
            f"（{iso(days[-1])} ~ {iso(days[0])}）；{len(codes)} 檔")
        for n, code in enumerate(codes, 1):
            have = full_days(code) | {r[0] for r in rows_by_code.get(code, [])} | set(empty.get(code, []))
            todo = [d for d in days if iso(d) not in have]
            if not todo:
                done_codes += 1
                continue
            got = 0
            known = known_days(code)
            for i, d in enumerate(todo):  # 新 → 舊
                if time.monotonic() > deadline:
                    raise TimeoutError
                day = iso(d)
                lv = client.query(code, d)
                if lv is None and day in known:
                    # 開放資料證明這週有資料卻查無：多半是 token 失效。重新載入頁面再試一次。
                    client.form = {}
                    lv = client.query(code, d)
                    if lv is None:
                        raise Blocked(f"{code} {day} 查無資料，但開放資料有這週；可能是查詢方式失效")
                if lv is None:
                    # 由新往舊查到第一個查無資料，通常是那時還沒上市／上櫃／登錄興櫃，
                    # 更舊的週次就不再查。
                    empty.setdefault(code, []).extend(iso(x) for x in todo[i:])
                    break
                else:
                    row = B.weekly_row(day, lv, None)
                    if row:
                        rows_by_code.setdefault(code, []).append(row)
                        got += 1
            new_weeks += got
            done_codes += 1
            write_json(CACHE, {"rows": rows_by_code, "empty": empty})
            log(f"[{n}/{len(codes)}] {code} 補 {got} 週（查無資料 {len(todo) - got} 週，未再查），"
                f"累計請求 {client.requests}")
    except TimeoutError:
        status, note = "timeout", f"到達時間上限 {args.max_minutes} 分鐘，下次執行會接著補"
    except Blocked as exc:
        status, note = "blocked", f"集保擋下請求，已停止：{exc}"
    finally:
        client.close()
        write_json(CACHE, {"rows": rows_by_code, "empty": empty})

    msg = (f"完成 {done_codes}/{len(codes)} 檔，新增 {new_weeks} 週，請求 {client.requests} 次。"
           + (f" {note}" if note else ""))
    log(msg)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"### 集保股權分散補資料\n\n{msg}\n")
    return 2 if status == "blocked" else 0


def apply(args) -> int:
    cache = read_json(Path(args.cache), {}) or {}
    rows_by_code: dict[str, list] = cache.get("rows") or {}
    prices = read_json(DATA_DIR / "prices.json", {}) or {}
    written = 0
    for code, rows in sorted(rows_by_code.items()):
        if not rows:
            continue
        path = B.WEEKLY_DIR / f"{code}.json"
        old = read_json(path, None)
        have = full_days(code)
        # 已有完整列的週次以現有資料為準（例如每日更新剛寫進的那週）
        fresh = [r for r in rows if r[0] not in have]
        if not fresh:
            continue
        new = B.merge_weekly(old, code, fresh, prices=prices)
        if new != old:
            write_json(path, new)
            written += 1
    log(f"併入逐週檔：改寫 {written} 檔（共 {len(rows_by_code)} 檔有資料）")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="查詢集保並寫進暫存檔")
    f.add_argument("--codes", default="", help="股票代號，空白或逗號分隔；排在產業清單前面")
    f.add_argument("--industry", default="", help="產業名稱（latest.json 的 i 欄），例如 生技醫療業")
    f.add_argument("--weeks", type=int, default=52, help="補最近幾週（集保約可查 52 週）")
    f.add_argument("--delay", type=float, default=2.5, help="兩次請求之間至少間隔幾秒")
    f.add_argument("--max-minutes", type=float, default=320, help="最多跑幾分鐘就收工")
    a = sub.add_parser("apply", help="把暫存檔併進 docs/data/tdcc_weekly/")
    a.add_argument("--cache", default=str(CACHE))
    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        if args.delay < 1:
            ap.error("--delay 至少 1 秒")
        return fetch(args)
    return apply(args)


if __name__ == "__main__":
    sys.exit(main())
