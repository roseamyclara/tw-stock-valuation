"""把每日收盤價整理成按月分檔，供「漲跌幅排行與族群」的自訂日期區間使用。

輸入：
    prices.json               近 70 個交易日（三市場，與固定區間同一份資料，範圍內以它為準）
    performance_history.json  上市／上櫃每日行情快取，用來補更早的日期
    closes/                   前次輸出；興櫃沒有歷史端點，滾出 prices.json 的日子靠這裡留存

輸出 docs/data/closes/：
    index.json    {"dates":  [由舊到新的交易日],
                   "esbFrom": 興櫃資料起始日,
                   "months": {"2026-12": 內容雜湊（前端當版本字串，避免讀到舊快取）},
                   "gaps":   {代號: [[前一筆索引, 當筆索引], ...]},   # 相鄰收盤超過漲跌停範圍
                   "newAreaTags": [新領域主題標籤]}
    2026-12.json  {"dates": [...], "p": {代號: [收盤價或 null, ...]}}   # 與 prices.json 同格式

價格未還原權息。漲跌幅由前端 assets/mover-range.js 計算，規則與 build_movers.py 相同。
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from build_movers import LIMIT, THEMES_PATH
from util import DATA_DIR, log, read_json, write_json

OUT_DIR = DATA_DIR / "closes"


def load_stored(out_dir: Path) -> dict[str, dict[str, float]]:
    """讀回前次輸出，轉成 {日期: {代號: 收盤價}}。"""
    days: dict[str, dict[str, float]] = {}
    for path in sorted(out_dir.glob("????-??.json")):
        # 壞檔直接報錯：當成空的會讓興櫃歷史（無處可補）被靜默清掉
        month = json.loads(path.read_text(encoding="utf-8"))
        for i, day in enumerate(month["dates"]):
            days[day] = {c: arr[i] for c, arr in month["p"].items() if arr[i] is not None}
    return days


def contiguous_history(history: dict, until: str) -> list[str]:
    """performance_history 裡與 until 相連的日期，由新到舊。

    快取另有三年前、五年前的零星片段（算長天期報酬用），中間有缺口，不能當連續行情。
    兩市場都查過才算數；查過但兩邊都沒行情的平日是休市，跳過後繼續往前。
    """
    out = []
    day = date.fromisoformat(until) - timedelta(days=1)
    while True:
        if day.weekday() < 5:
            markets = history.get(day.isoformat(), {})
            if "listed" not in markets or "otc" not in markets:
                return out
            if markets["listed"] or markets["otc"]:
                out.append(day.isoformat())
        day -= timedelta(days=1)


def merge(stored: dict, history: dict, prices: dict, codes: set[str]) -> dict[str, dict[str, float]]:
    days = {d: dict(v) for d, v in stored.items()}
    dates = prices["dates"]
    for day in contiguous_history(history, dates[0]):
        target = days.setdefault(day, {})
        for market in ("listed", "otc"):
            for code, values in history[day][market].items():
                if code in codes:
                    target.setdefault(code, values[0])
    for i, day in enumerate(dates):
        days[day] = {c: arr[i] for c, arr in prices["p"].items() if i < len(arr) and arr[i] is not None}
    return dict(sorted(days.items()))


def find_gaps(days: dict[str, dict[str, float]], codes: set[str]) -> dict[str, list[list[int]]]:
    """相鄰兩筆收盤的變動超過 LIMIT 的位置（分割、減資、除權），判斷同 build_movers.has_gap。"""
    gaps: dict[str, list[list[int]]] = {}
    prev: dict[str, tuple[int, float]] = {}
    for i, closes in enumerate(days.values()):
        for code, price in closes.items():
            if code not in codes:
                continue
            if code in prev and abs(price / prev[code][1] - 1) > LIMIT:
                gaps.setdefault(code, []).append([prev[code][0], i])
            prev[code] = (i, price)
    return dict(sorted(gaps.items()))


def build(stored: dict, history: dict, prices: dict, rows: list, new_area_tags: list[str]) -> tuple[dict, dict]:
    """回傳 (index, {月份: 月檔內容})。"""
    market = {r["c"]: r["m"] for r in rows}
    limited = {c for c, m in market.items() if m in ("listed", "otc")}
    days = merge(stored, history, prices, limited)

    months: dict[str, dict] = {}
    for day in days:
        months.setdefault(day[:7], {"dates": [], "p": {}})["dates"].append(day)
    for month in months.values():
        codes = sorted({c for d in month["dates"] for c in days[d]})
        month["p"] = {c: [days[d].get(c) for d in month["dates"]] for c in codes}

    esb = {d: sum(market.get(c) == "esb" for c in closes) for d, closes in days.items()}
    # 轉上市櫃或零星幾檔不算；要有當前規模一半以上才視為興櫃行情開始
    esb_from = next((d for d, n in esb.items() if n and n * 2 >= max(esb.values())), None)
    index = {
        "dates": list(days),
        "esbFrom": esb_from,
        "months": {
            ym: hashlib.sha1(json.dumps(m, separators=(",", ":")).encode()).hexdigest()[:10]
            for ym, m in months.items()
        },
        "gaps": find_gaps(days, limited),
        "newAreaTags": new_area_tags,
    }
    return index, months


def main() -> int:
    prices = read_json(DATA_DIR / "prices.json", None)
    rows = read_json(DATA_DIR / "latest.json", [])
    if not prices or not prices.get("dates") or not rows:
        log("缺少 prices.json 或 latest.json，跳過")
        return 0
    themes = (read_json(THEMES_PATH, {}) or {}).get("themes") or []
    index, months = build(
        load_stored(OUT_DIR),
        read_json(DATA_DIR / "performance_history.json", {}),
        prices,
        rows,
        [t["tag"] for t in themes if isinstance(t, dict) and t.get("tag")],
    )
    old = read_json(OUT_DIR / "index.json", {}).get("months", {})
    changed = [ym for ym, h in index["months"].items() if old.get(ym) != h]
    for ym in changed:
        write_json(OUT_DIR / f"{ym}.json", months[ym])
    write_json(OUT_DIR / "index.json", index)
    log(f"收盤價 {index['dates'][0]} → {index['dates'][-1]}，{len(index['dates'])} 個交易日"
        f"（興櫃從 {index['esbFrom']}），更新 {len(changed)} 個月檔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
