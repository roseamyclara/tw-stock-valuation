"""毛利率轉型：從長期低毛利，站上高毛利的公司。只用站上已保存的資料，不另外連網。

輸入
  docs/data/latest.json             代號、名稱、市場、產業、市值（元）
  docs/data/fin_history/<c>.json    季毛利率／營業利益率（%）、月營收（千元）
  scripts/margin_shift_labels.json  人工分類（只讀，程式不改寫）

輸出 docs/data/margin_shift.json

規則（全部要符合）
  1. 季毛利率至少 20 季，最近 8 季沒有缺；最近四季營收 5 億以上；不含金融保險與生技醫療。
  2. 以前的毛利率＝歷史上任意連續 12 季毛利率中位數的最低值，25% 以下。那 12 季是「基期」。
  3. 最近四季毛利率 30% 以上、比以前高超過 10 個百分點，
     而且比基期結束以前（含）任何連續四季的毛利率都高 5 個百分點以上。
  4. 最近 8 季至少 7 季，單季毛利率高於「以前＋6 個百分點」。
  5. 最近四季毛利是基期平均一年毛利的 1.5 倍以上；營業利益率比基期中位數高 5 個百分點以上。
  6. 毛利率上升幅度，比同產業公司的中位數多 8 個百分點以上。
四季毛利率以營收加權（四季毛利合計 ÷ 四季營收合計）；單季毛利＝單季營收 × 毛利率。

程式分不出漲價和真的轉型，所以分類只來自人工檔。沒有分類的一律是「待分類」，不自動寫成轉型。
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict

from build_screener import finite, latest_quarter, q_index, q_label, quarter_revenue
from util import DATA_DIR, ROOT, log, now_taipei, read_json, write_json

LABELS = ROOT / "scripts" / "margin_shift_labels.json"
UNSORTED = "待分類"
EXCLUDED = ("金融", "保險", "證券", "生技醫療")

MIN_QUARTERS = 20
MIN_REVENUE = 5e5       # 千元＝5 億
BASE = 12
OLD_MAX = 25.0
NOW_MIN = 30.0
RISE_MIN = 10.0
OVER_OLD_HIGH = 5.0
HOLD_OVER = 6.0
HOLD_OF, HOLD_MIN = 8, 7
GROSS_TIMES = 1.5
OP_RISE = 5.0
OVER_INDUSTRY = 8.0


def excluded(industry: str | None) -> bool:
    return any(w in (industry or "") for w in EXCLUDED)


def year_margin(gm: dict, rev: dict, end: int) -> tuple[float, float] | None:
    """end 那一季往前四季的 (加權毛利率 %, 營收千元)；缺任何一季就不算。"""
    qs = range(end - 3, end + 1)
    if any(gm.get(i) is None or rev.get(i) is None for i in qs):
        return None
    total = sum(rev[i] for i in qs)
    if total <= 0:
        return None
    return sum(gm[i] * rev[i] for i in qs) / total, total


def measure(fin: dict, newest: int) -> dict | None:
    """單一公司的各項數字；資料不足就回傳 None。"""
    margin = fin.get("margin") or {}
    gm, om, rev = {}, {}, {}
    for label, row in margin.items():
        i = q_index(label)
        if i is None or not isinstance(row, list) or not row or not finite(row[0]):
            continue
        gm[i] = float(row[0])
        om[i] = float(row[1]) if len(row) > 1 and finite(row[1]) else None
        rev[i] = quarter_revenue(fin.get("rev") or {}, label)
    if len(gm) < MIN_QUARTERS or any(i not in gm for i in range(newest - HOLD_OF + 1, newest + 1)):
        return None
    now = year_margin(gm, rev, newest)
    if now is None:
        return None

    base = None
    for s in sorted(gm):
        window = range(s, s + BASE)
        if all(i in gm for i in window):
            med = statistics.median(gm[i] for i in window)
            if base is None or med < base[0]:
                base = (med, s)
    if base is None:
        return None
    old, start = base
    end = start + BASE - 1

    old_years = [y[0] for i in range(min(gm) + 3, end + 1) if (y := year_margin(gm, rev, i))]
    gross = [gm[i] * rev[i] / 100 for i in range(start, end + 1) if rev[i] is not None]
    ops = [om[i] for i in range(start, end + 1) if om[i] is not None]
    now_ops = [om[i] for i in range(newest - 3, newest + 1)]
    if not old_years or not gross or not ops or any(v is None for v in now_ops):
        return None
    gross_old = sum(gross) / len(gross) * 4
    return {
        "old": old, "from": start, "to": end, "oldHigh": max(old_years),
        "now": now[0], "rise": now[0] - old, "revenue": now[1],
        "hold": sum(gm[i] > old + HOLD_OVER for i in range(newest - HOLD_OF + 1, newest + 1)),
        "gross": now[0] * now[1] / 100, "grossOld": gross_old,
        "opOld": statistics.median(ops),
        "op": sum(om[i] * rev[i] for i in range(newest - 3, newest + 1)) / now[1],
        "gm": gm,
    }


def checks(x: dict, industry: str | None, industry_rise: float) -> list[bool]:
    return [
        not excluded(industry),
        x["revenue"] >= MIN_REVENUE,
        x["old"] <= OLD_MAX,
        x["now"] >= NOW_MIN and x["rise"] > RISE_MIN and x["now"] >= x["oldHigh"] + OVER_OLD_HIGH,
        x["hold"] >= HOLD_MIN,
        x["gross"] >= GROSS_TIMES * x["grossOld"] and x["gross"] > 0,
        x["op"] - x["opOld"] >= OP_RISE,
        x["rise"] >= industry_rise + OVER_INDUSTRY,
    ]


def label_of(code: str, book: dict) -> dict:
    """人工分類；沒有、或分類名稱不在清單裡，都是待分類。"""
    hit = (book.get("labels") or {}).get(code) or {}
    if hit.get("cat") not in (book.get("categories") or []):
        return {"cat": UNSORTED}
    out = {"cat": hit["cat"], "checked": hit.get("checked") is True}
    if hit.get("why"):
        out["why"] = str(hit["why"])
    return out


def build(rows: list[dict], fins: dict[str, dict], book: dict) -> dict:
    ends = Counter(last for f in fins.values() if (last := latest_quarter(f.get("margin") or {})))
    if not ends:
        raise SystemExit("沒有可用的利潤率歷史")
    newest_label = max(ends, key=lambda k: (ends[k], q_index(k)))
    newest = q_index(newest_label)

    measured = {}
    for r in rows:
        x = measure(fins.get(str(r["c"])) or {}, newest)
        if x:
            measured[str(r["c"])] = (r, x)
    rises = defaultdict(list)
    for r, x in measured.values():
        rises[r.get("i")].append(x["rise"])
    industry_rise = {i: statistics.median(v) for i, v in rises.items()}

    out = []
    for code, (r, x) in measured.items():
        ref = industry_rise[r.get("i")]
        if not all(checks(x, r.get("i"), ref)):
            continue
        first = min(x["gm"])
        out.append({
            "c": code, "n": r.get("n"), "m": r.get("m"), "i": r.get("i"), "cap": r.get("cap"),
            **label_of(code, book),
            "old": round(x["old"], 2), "from": q_label(x["from"]), "to": q_label(x["to"]),
            "oldHigh": round(x["oldHigh"], 2), "now": round(x["now"], 2), "rise": round(x["rise"], 2),
            "hold": x["hold"], "revenue": round(x["revenue"] / 1e5, 2),
            "gross": round(x["gross"] / 1e5, 2), "grossOld": round(x["grossOld"] / 1e5, 2),
            "opOld": round(x["opOld"], 2), "op": round(x["op"], 2),
            "indRise": round(ref, 2),
            "first": q_label(first),
            "gm": [round(x["gm"][i], 2) if i in x["gm"] else None for i in range(first, newest + 1)],
        })
    out.sort(key=lambda s: -s["rise"])
    return {
        "asOf": {"quarter": newest_label, "builtAt": now_taipei().isoformat(timespec="seconds")},
        "total": len(rows), "measured": len(measured),
        "categories": (book.get("categories") or []) + [UNSORTED],
        "stocks": out,
    }


def main() -> int:
    rows = read_json(DATA_DIR / "latest.json", []) or []
    if not rows:
        raise SystemExit("latest.json 沒有可用股票母體")
    book = read_json(LABELS, {}) or {}
    fins = {str(r["c"]): read_json(DATA_DIR / "fin_history" / f"{r['c']}.json", {}) or {} for r in rows}
    result = build(rows, fins, book)
    write_json(DATA_DIR / "margin_shift.json", result, compact=True)
    cats = Counter(s["cat"] for s in result["stocks"])
    log(f"毛利率轉型：{len(result['stocks'])} 檔（{result['asOf']['quarter']}，算得出來的 {result['measured']} 檔）；"
        + "、".join(f"{k} {v}" for k, v in cats.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
