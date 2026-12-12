"""算漲幅排行與「最近在漲什麼族群」。

讀 prices.json（每日收盤價）、latest.json（名稱／市場）、
tags_merged.json（業務標籤，若不存在則退回 tags.json）與
scripts/new_area_themes.json（法說會重點新領域主題清單），
輸出 docs/data/movers.json：

    {"asOf": "2026-08-28",
     "periods": {
       "d1": {"days": 1, "from": "2026-08-27",
              "markets": {"listed": [ {c,n,r,p,t}, ... ], "otc": [...], "esb": [...]},   # 漲幅由高到低
              "losers":  {"listed": [...], "otc": [...], "esb": [...]},                # 跌幅由低到高
              "groups": [ {tag, n, med, top:[代號], members:[[代號,漲跌幅%], ...]}, ... ],     # 全部市場全部標籤，中位數由高到低（相容保留）
              "groupsDown": [ {tag, n, med, top:[代號], members:[[代號,漲跌幅%], ...]}, ... ], # 全部市場全部標籤，中位數由低到高（相容保留）
              "newAreaGroups": [ {tag, n, med, q, top:[代號], members:[[代號,漲跌幅%], ...]}, ... ],     # 全部市場新領域主題，q=P75 > 0 由高到低（相容保留）
              "newAreaGroupsDown": [ {tag, n, med, q, top:[代號], members:[[代號,漲跌幅%], ...]}, ... ], # 全部市場新領域主題，q=P25 < 0 由低到高（相容保留）
              "groupsByMarket": {
                "listed": {"groups": [...], "groupsDown": [...], "newAreaGroups": [...], "newAreaGroupsDown": [...]},
                "otc":    {...},
                "esb":    {...}}}}}

舊版全部標籤族群用「中位數（med）」排名而不是平均：一檔飆股就能把平均拉起來，中位數要
多數成員一起漲才會高，比較接近「這個族群在動」的直覺。

新版新領域主題族群（newAreaGroups／newAreaGroupsDown）成員跨度較廣，改用四分位數
（statistics.quantiles(vals, n=4, method="inclusive")）：漲幅取第 75 百分位數（P75 > 0，
由高到低）、跌幅取第 25 百分位數（P25 < 0，由低到高），輸出在 q 欄位，並保留 med 供參考。

groupsByMarket 依市場（listed／otc／esb）各自以該市場股票套用上述相同規則計算，
每個族群成員至少 MIN_GROUP=3 檔，且 members 僅包含該市場的股票。
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from statistics import median, quantiles

from util import DATA_DIR, log, read_json, rnd, write_json

SCRIPT_DIR = Path(__file__).resolve().parent
THEMES_PATH = SCRIPT_DIR / "new_area_themes.json"
PERIODS = {"d1": 1, "d5": 5, "d10": 10, "d30": 30}
TOP_N = 40          # 每個市場列出的檔數
MIN_GROUP = 3       # 族群至少要有幾檔才納入排名
TOP_GROUPS = 25
LIMIT = 0.105       # 上市櫃單日漲跌幅上限 10%，含跳檔誤差；超過代表分割、減資或除權，價格不連續


def main() -> int:
    prices = read_json(DATA_DIR / "prices.json", None)
    rows = read_json(DATA_DIR / "latest.json", [])
    tags_path = DATA_DIR / "tags_merged.json"
    if not tags_path.exists():
        tags_path = DATA_DIR / "tags.json"
    tags = read_json(tags_path, {}) or {}
    themes_cfg = read_json(THEMES_PATH, {}) or {}
    new_area_tags = {
        item["tag"]
        for item in (themes_cfg.get("themes") or [])
        if isinstance(item, dict) and item.get("tag")
    }
    if not prices or not prices.get("dates") or not rows:
        log("缺少 prices.json 或 latest.json，跳過")
        return 0

    dates = prices["dates"]
    px = prices["p"]
    meta = {r["c"]: r for r in rows}
    log(f"價格資料 {len(dates)} 個交易日、{len(px)} 檔")

    def price_at(code: str, idx: int) -> float | None:
        """取第 idx 個交易日的收盤價；當天沒有就往前找最多 3 天（停牌／無成交）。"""
        arr = px.get(code)
        if not arr or idx < 0 or idx >= len(arr):
            return None
        for j in range(idx, max(-1, idx - 4), -1):
            if arr[j] is not None:
                return arr[j]
        return None

    def has_gap(code: str, start: int, end: int) -> bool:
        """期間內任一天收盤相對前一筆收盤超過漲跌停範圍。"""
        arr = px.get(code) or []
        prev = None
        for j in range(max(0, start), min(end, len(arr) - 1) + 1):
            v = arr[j]
            if v is None:
                continue
            if prev and abs(v / prev - 1) > LIMIT:
                return True
            prev = v
        return False

    out: dict = {"asOf": dates[-1], "tradingDays": len(dates), "periods": {}}
    last = len(dates) - 1

    for key, n in PERIODS.items():
        base_i = last - n
        if base_i < 0:
            log(f"{key}：資料只有 {len(dates)} 天，不足 {n + 1} 天，略過")
            continue

        returns: dict[str, float] = {}
        for code in meta:
            now = price_at(code, last)
            then = price_at(code, base_i)
            if now and then and then > 0:
                if meta[code]["m"] in ("listed", "otc") and has_gap(code, base_i, last):
                    continue  # 期間內有分割／減資造成的價格斷層，算出來的不是真的漲跌
                returns[code] = (now / then - 1) * 100

        def item(c: str, r: float) -> dict:
            return {
                "c": c,
                "n": meta[c]["n"],
                "r": rnd(r),
                "p": meta[c].get("p"),
                "t": tags.get(c, [])[:3],
                "i": meta[c].get("i"),
            }

        markets: dict[str, list] = {}
        losers: dict[str, list] = {}
        for m in ("listed", "otc", "esb"):
            sel = [(c, r) for c, r in returns.items() if meta[c]["m"] == m]
            sel.sort(key=lambda x: (-x[1], x[0]))
            markets[m] = [item(c, r) for c, r in sel[:TOP_N] if r > 0]
            sel.sort(key=lambda x: (x[1], x[0]))
            losers[m] = [item(c, r) for c, r in sel[:TOP_N] if r < 0]

        # 族群：把每個標籤底下所有有報酬率的成員聚在一起（全部市場與依市場分開各算一次）
        def compute_groups(sub_returns: dict[str, float]) -> tuple[dict[str, list], int]:
            by_tag: dict[str, list[tuple[str, float]]] = defaultdict(list)
            for code, r in sub_returns.items():
                for t in dict.fromkeys(tags.get(code, [])):
                    by_tag[t].append((code, r))
            groups = []
            for tag, members in by_tag.items():
                if len(members) < MIN_GROUP:
                    continue
                vals = [r for _, r in members]
                p25, _, p75 = quantiles(vals, n=4, method="inclusive")
                members_up = sorted(members, key=lambda x: (-x[1], x[0]))
                members_down = sorted(members, key=lambda x: (x[1], x[0]))
                groups.append({
                    "tag": tag,
                    "n": len(members),
                    "med": rnd(median(vals)),
                    "p75": rnd(p75),
                    "p25": rnd(p25),
                    "top": [c for c, _ in members_up[:3]],
                    "bottom": [c for c, _ in members_down[:3]],
                    "membersUp": [[c, rnd(r)] for c, r in members_up],
                    "membersDown": [[c, rnd(r)] for c, r in members_down],
                })
            groups.sort(key=lambda g: (-(g["med"] or 0), g["tag"]))
            up = [
                {"tag": g["tag"], "n": g["n"], "med": g["med"], "top": g["top"], "members": g["membersUp"]}
                for g in groups if (g["med"] or 0) > 0
            ][:TOP_GROUPS]
            down = [
                {"tag": g["tag"], "n": g["n"], "med": g["med"], "top": g["bottom"], "members": g["membersDown"]}
                for g in reversed(groups) if (g["med"] or 0) < 0
            ][:TOP_GROUPS]
            new_area = [g for g in groups if g["tag"] in new_area_tags]
            new_up = [
                {"tag": g["tag"], "n": g["n"], "med": g["med"], "q": g["p75"], "top": g["top"], "members": g["membersUp"]}
                for g in sorted(new_area, key=lambda g: (-(g["p75"] or 0), g["tag"]))
                if (g["p75"] or 0) > 0
            ]
            new_down = [
                {"tag": g["tag"], "n": g["n"], "med": g["med"], "q": g["p25"], "top": g["bottom"], "members": g["membersDown"]}
                for g in sorted(new_area, key=lambda g: ((g["p25"] or 0), g["tag"]))
                if (g["p25"] or 0) < 0
            ]
            return {
                "groups": up,
                "groupsDown": down,
                "newAreaGroups": new_up,
                "newAreaGroupsDown": new_down,
            }, len(groups)

        all_groups, total_groups = compute_groups(returns)
        groups_by_market: dict[str, dict[str, list]] = {}
        for m in ("listed", "otc", "esb"):
            m_returns = {c: r for c, r in returns.items() if meta[c]["m"] == m}
            groups_by_market[m], _ = compute_groups(m_returns)

        out["periods"][key] = {
            "days": n,
            "from": dates[base_i],
            "counts": {m: sum(1 for c in returns if meta[c]["m"] == m) for m in ("listed", "otc", "esb")},
            "markets": markets,
            "losers": losers,
            "groups": all_groups["groups"],
            "groupsDown": all_groups["groupsDown"],
            "newAreaGroups": all_groups["newAreaGroups"],
            "newAreaGroupsDown": all_groups["newAreaGroupsDown"],
            "groupsByMarket": groups_by_market,
        }
        log(
            f"{key}（{dates[base_i]} → {dates[last]}）：{len(returns)} 檔、"
            f"{total_groups} 個族群（新領域 漲 {len(all_groups['newAreaGroups'])}／跌 {len(all_groups['newAreaGroupsDown'])}）"
        )

    write_json(DATA_DIR / "movers.json", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
