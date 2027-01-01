"""附註合約負債的自動檢查：可疑的金額先不顯示，標成「待確認」。純計算，不連網。

只檢查從財報附註讀來的金額（資產負債表主表列出的是官方電子檔，不檢查）：
1. 超過科目：附註的合約負債帳列在「其他流動負債」「其他非流動負債」裡，不可能比那個科目還大。
   非流動的和其他非流動負債比；財報沒分流動與非流動時，和兩個科目的合計比。
   資產負債表自己列出一行合約負債、金額也相同的（contractOnFace），不在「其他」裡，不比。
   金融業的資產負債表不分流動與非流動，改和「其他負債」比。
2. 差太多：和前一個有金額的季別相差 JUMP_TIMES 倍以上、而且差額超過 JUMP_AMOUNT。
   官方電子檔的 0 常是「主表沒有這一行」，不算有金額，不拿來比。
   金額小的公司一兩筆訂單就會差很多倍，所以兩個條件都要成立。
3. 同一份財報：最近一期超過科目時，同一份財報補上的去年底、去年同期多半錯在同一處；
   那兩期自己還沒有科目可以比的話，一起保留。

人工對過財報原文、確定正確的，記在 docs/data/contract_confirmed.json：{代號: {季別: 金額（元）}}。
金額一樣才放行；之後讀到不同的金額會重新檢查。
"""
from __future__ import annotations

from typing import Any

from util import DATA_DIR, log, read_json

CONFIRMED = DATA_DIR / "contract_confirmed.json"
FIELDS = ("contractCurrent", "contractNoncurrent", "contractTotal")
JUMP_TIMES = 10
JUMP_AMOUNT = 10_000_000


def shown(row: dict[str, Any]) -> tuple[str, int] | None:
    """網站拿來比較的那個金額：流動優先，沒分就用總額"""
    return next(((k, row[k]) for k in ("contractCurrent", "contractTotal") if row.get(k) is not None), None)


def release(row: dict[str, Any]) -> None:
    """把上次保留的金額放回來，重新檢查"""
    hold = row.pop("contractHold", None)
    if row.get("contractWhy") == "review":
        row.pop("contractWhy")
    for key, value in ((hold or {}).get("values") or {}).items():
        if row.get(key) is None:
            row[key] = row[f"{key}Note"] = value
            row[f"{key}Source"] = row["data_source"] = "notes"
            row.setdefault("status", {})[key] = "reported_in_notes"


def has_account(row: dict[str, Any]) -> bool:
    return any(row.get(k) is not None for k in ("otherCurrentLiabilities", "otherNoncurrentLiabilities", "otherLiabilities"))


def needs_account(row: dict[str, Any]) -> bool:
    """附註有金額（或正在保留），但還沒有科目可以比"""
    return not has_account(row) and bool(from_notes(row) or row.get("contractHold")) and not row.get("otherLiabilitiesChecked")


def over_account(row: dict[str, Any], noted: list[str]) -> dict[str, Any] | None:
    current, noncurrent = row.get("otherCurrentLiabilities"), row.get("otherNoncurrentLiabilities")
    checks = [("contractCurrent", current, "其他流動負債"), ("contractNoncurrent", noncurrent, "其他非流動負債")]
    if not {"contractCurrent", "contractNoncurrent"} & set(noted) and row.get("contractCurrent") is None and row.get("contractNoncurrent") is None \
            and None not in (current, noncurrent):
        checks.append(("contractTotal", current + noncurrent, "其他流動與非流動負債合計"))
    if current is None and noncurrent is None:
        checks = [(k, row.get("otherLiabilities"), "其他負債") for k in FIELDS]
    on_face = row.get("contractOnFace") or []
    for key, limit, name in checks:
        if key in on_face or (key == "contractTotal" and on_face):
            continue
        if key in noted and limit is not None and row[key] > limit:
            return {"why": "over", "value": row[key], "ref": limit, "refName": name}
    return None


def put_on_hold(row: dict[str, Any], noted: list[str], found: dict[str, Any]) -> None:
    row["contractHold"] = {**found, "values": {k: row[k] for k in noted}}
    for k in noted:
        row[k] = row[f"{k}Note"] = row[f"{k}Source"] = None
        row.setdefault("status", {})[k] = "to_confirm"
    row["contractWhy"] = "review"
    row["data_source"] = "balance_sheet" if any(row.get(k) is not None for k in FIELDS) else None


def from_notes(row: dict[str, Any]) -> list[str]:
    return [k for k in FIELDS if row.get(k) is not None and row.get(f"{k}Source") == "notes"]


def jumped(value: int, before: int) -> bool:
    small, big = sorted((abs(value), abs(before)))
    return big - small > JUMP_AMOUNT and big >= small * JUMP_TIMES


def review(periods: dict[str, dict[str, Any]], confirmed: dict[str, int] | None = None) -> list[str]:
    """檢查一家公司，回傳待確認的季別。可以重複跑，結果一樣。"""
    confirmed, held = confirmed or {}, []
    last: dict[str, tuple[str, int]] = {}         # 科目 -> 前一個有金額的季別
    for period in sorted(periods):
        row = periods[period]
        release(row)
        noted = from_notes(row)
        now = shown(row)
        if noted and not (now and confirmed.get(period) == now[1]):
            found = over_account(row, noted)
            before = last.get(now[0]) if now else None
            if not found and now and now[0] in noted and before and jumped(now[1], before[1]):
                found = {"why": "jump", "value": now[1], "ref": before[1], "refPeriod": before[0]}
            if found:
                put_on_hold(row, noted, found)
                held.append(period)
                now = None
        for k in FIELDS:
            if now and row.get(k):
                last[k] = (period, row[k])
    for period in [p for p in held if periods[p]["contractHold"]["why"] == "over" and periods[p].get("notesPdfFilename")]:
        for other, row in periods.items():
            noted, now = from_notes(row), shown(row)
            if noted and now and row.get("contractFrom") == periods[period]["notesPdfFilename"] and not has_account(row) \
                    and confirmed.get(other) != now[1]:
                put_on_hold(row, noted, {"why": "same", "value": now[1], "refPeriod": period})
                held.append(other)
    return sorted(held)


def review_docs(docs: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    confirmed = read_json(CONFIRMED, {}) or {}
    held = {c: p for c, d in docs.items() if (p := review(d.get("periods") or {}, confirmed.get(c)))}
    if held:
        log("合約負債待確認：" + "；".join(f"{c} {'、'.join(p)}" for c, p in sorted(held.items())))
    return held
