"""每檔個股的股本（實收資本額，新台幣元），個股指標的「股本」欄用。

來源
    openapi.twse.com.tw  t187ap03_L 上市公司、t187ap03_P 公開發行公司 基本資料，欄位「實收資本額」
    www.tpex.org.tw      mopsfin_t187ap03_O 上櫃、_R 興櫃 公司基本資料，欄位 Paidin.Capital.NTDollars
    mopsov.twse.com.tw   t05st03 單一公司基本資料：網站上有、四份名單都沒有的才單查（轉板當天、剛下市的公司）
直接用官方的實收資本額，不用「股數 × 10 元」：有些公司面額不是 10 元或沒有面額，存託憑證的面額是外幣，
發行股數的報表也不含私募股和特別股。實收資本額已經換算成新台幣，並含特別股與私募股。

輸出 docs/data/capital.json
    {checked: 查詢日, asOf: 官方資料日（各名單中最舊的一天）, d: {代號: 元}, one: [單查到的代號], gone: [已不繼續公開發行的代號]}

用法
    python capital.py daily    每日更新；一天查一次，當天查過就跳過
"""
from __future__ import annotations

import re
import sys

import conditions as C
import sources as S
from util import DATA_DIR, log, now_taipei, num, read_json, roc_to_date, write_json

OUT = DATA_DIR / "capital.json"
# 順序就是優先序：剛轉板的公司可能同時在兩份名單
LISTS = {
    "listed": (f"{S.TWSE_API}/opendata/t187ap03_L", 900),
    "otc": (f"{S.TPEX}/mopsfin_t187ap03_O", 700),
    "esb": (f"{S.TPEX}/mopsfin_t187ap03_R", 250),
    "public": (f"{S.TWSE_API}/opendata/t187ap03_P", 100),
}
ONE = "https://mopsov.twse.com.tw/mops/web/ajax_t05st03"
MAX_ONE = 20        # 單查的上限；超過代表名單本身有問題
KEEP = 0.98         # 有股本的檔數不能比上次少太多


def parse_list(rows: list[dict]) -> tuple[dict[str, int], str | None]:
    """整份名單 → ({代號: 元}, 官方資料日)。"""
    out: dict[str, int] = {}
    day = None
    for r in rows:
        code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or "").strip()
        cap = num(r.get("實收資本額") or r.get("Paidin.Capital.NTDollars"))
        if len(code) == 4 and code.isdigit() and cap and cap > 0:
            out[code] = int(cap)
        day = day or roc_to_date(str(r.get("出表日期") or r.get("Date") or ""))
    return out, day.isoformat() if day else None


def parse_one(text: str, code: str) -> int | None:
    """單一公司頁 → 元；None 表示已不繼續公開發行。看不懂的頁面丟 Unexpected，不當成沒有。"""
    t = " ".join(re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ").split())
    if re.search(rf"該\s*{code}\s*公開發行公司不繼續公開發行", t):
        return None
    m = re.search(r"股票代號\s*(\d{4})\b", t)
    cap = re.search(r"實收資本額\s*([\d,]+)\s*元", t)
    if not m or m[1] != code or not cap or not num(cap[1]):
        raise C.K.Unexpected(f"{code} 公司基本資料看不懂：{t[:80]}")
    return int(num(cap[1]))


def build(codes: list[str], old: dict, fetch_list, fetch_one, today: str) -> dict:
    """名單抓不到就整份失敗（沿用上次的檔案）；單查失敗的個股沿用上次的值。"""
    found: dict[str, int] = {}
    days = []
    for name, (url, least) in LISTS.items():
        rows, day = parse_list(fetch_list(url))
        if len(rows) < least and name != "public":
            raise RuntimeError(f"{name} 只有 {len(rows)} 家，名單不完整")
        if name != "public" and day:
            days.append(day)
        log(f"  {name}：{len(rows)} 家，資料日 {day}")
        for c, v in rows.items():
            found.setdefault(c, v)

    missing = [c for c in codes if c not in found]
    if len(missing) > MAX_ONE:
        raise RuntimeError(f"名單外有 {len(missing)} 檔，超過單查上限")
    one, gone = [], []
    for c in missing:
        try:
            v = fetch_one(c)
        except Exception as exc:  # noqa: BLE001  單查失敗不影響其他個股
            log(f"  {c} 單查失敗：{exc}")
            if c in (old.get("d") or {}):
                found[c] = old["d"][c]
                one.append(c)
            elif c in (old.get("gone") or []):
                gone.append(c)
            continue
        if v is None:
            gone.append(c)
        else:
            found[c] = v
            one.append(c)
    d = {c: found[c] for c in codes if c in found}
    if len(d) < len(old.get("d") or {}) * KEEP:
        raise RuntimeError(f"只有 {len(d)} 檔有股本，比上次少太多")
    return {"checked": today, "asOf": min(days) if days else None, "d": d, "one": one, "gone": gone}


def main() -> int:
    if sys.argv[1:] != ["daily"]:
        print(__doc__)
        return 2
    codes = sorted(r["c"] for r in read_json(DATA_DIR / "latest.json", []) or [])
    old = read_json(OUT, {}) or {}
    today = now_taipei().date().isoformat()
    # 新加入的個股等不到明天也沒關係；四份名單和單查加起來一天約 10 次請求
    if old.get("checked") == today:
        log("股本今天查過了，跳過")
        return 0
    client = None

    def one(code: str) -> int | None:
        nonlocal client
        client = client or C.Client(tries=2)
        return client.post(ONE, {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "queryName": "co_id",
                                 "inpuType": "co_id", "TYPEK": "all", "co_id": code}, lambda t: parse_one(t, code))

    try:
        doc = build(codes, old, S.get_json, one, today)
    finally:
        if client:
            client.close()
    write_json(OUT, doc)
    log(f"股本：{len(doc['d'])}/{len(codes)} 檔，單查 {doc['one']}，已不公開發行 {doc['gone']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
