"""把 SEC 交割失敗檔的收盤價整理成每檔 ETF 的日價格，並還原股票分割。

檔案上的日期是交割日 D，價格是「前一個交易日」的收盤價，所以一律往前移一個交易日。
用 N-PORT 每月總報酬核對過：往前移一天時月報酬中位誤差 0.09 個百分點，不移或移兩天都超過 1.7。
"""
from __future__ import annotations

import bisect
import gzip
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

SPECIAL = {"2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09"}   # 颶風與國葬休市


def _nth(y: int, m: int, wd: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta((wd - d.weekday()) % 7 + 7 * (n - 1))
    return d


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mo, da = divmod(h + m - 7 * n + 114, 31)
    return date(y, mo, da + 1)


def holidays(y: int) -> set[str]:
    def seen(m: int, d: int) -> date | None:
        x = date(y, m, d)
        if x.weekday() == 5:
            return None if (m, d) == (1, 1) else x - timedelta(1)
        return x + timedelta(1) if x.weekday() == 6 else x

    last_mon = date(y, 5, 31)
    last_mon -= timedelta(last_mon.weekday())
    out = [seen(1, 1), _nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - timedelta(2), last_mon,
           seen(7, 4), _nth(y, 9, 0, 1), _nth(y, 11, 3, 4), seen(12, 25)]
    if y >= 2022:
        out.append(seen(6, 19))
    return {d.isoformat() for d in out if d} | SPECIAL


def trading_days(a: str, b: str) -> list[str]:
    """NYSE 交易日，含頭尾。"""
    d, end, out = date.fromisoformat(a), date.fromisoformat(b), []
    hol: dict[int, set[str]] = {}
    while d <= end:
        h = hol.setdefault(d.year, holidays(d.year))
        if d.weekday() < 5 and d.isoformat() not in h:
            out.append(d.isoformat())
        d += timedelta(1)
    return out


def load_ftd(folder: Path, symbols: set[str]) -> dict[str, list[tuple[str, float, str]]]:
    """代號 → [(收盤日, 價格, CUSIP)]。同一 CUSIP 改過代號的，併到現在的代號。"""
    raw: dict[str, list] = defaultdict(list)      # cusip → [(交割日, 代號, 價格, 名稱)]
    bysym: dict[str, dict[str, list[str]]] = defaultdict(dict)
    files = sorted(folder.glob("ftd_*.txt.gz"))
    for f in files:
        with gzip.open(f, "rt", encoding="utf8", errors="replace") as fh:
            for line in fh:
                d, c, s, p, n = line.rstrip("\n").split("|", 4)
                try:
                    v = float(p)
                except ValueError:
                    continue
                if v < 0.02:
                    continue
                raw[c].append((d, s, v, n))
                if s in symbols:
                    span = bysym[s].setdefault(c, [d, d, n, v, v])
                    span[1], span[4] = d, v
    lo = min(r[0][0] for r in raw.values())
    hi = max(r[-1][0] for r in raw.values())
    iso = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:]}"  # noqa: E731
    days = trading_days((date.fromisoformat(iso(lo)) - timedelta(10)).isoformat(), iso(hi))
    prev = lambda d: days[bisect.bisect_left(days, iso(d)) - 1]  # noqa: E731

    out = {}
    for s in symbols:
        spans = sorted(((v[0], v[1], c, v[2], v[3], v[4]) for c, v in bysym.get(s, {}).items()), key=lambda x: x[1], reverse=True)
        if not spans:
            continue
        chain = [spans[0]]
        for sp in spans[1:]:                      # 往回接：同發行人、名稱相近，或時間和價格都接得上
            head = chain[-1]
            gap = (date.fromisoformat(iso(head[0])) - date.fromisoformat(iso(sp[1]))).days
            same = sp[2][:6] == head[2][:6] or sp[3][:8].upper() == head[3][:8].upper()
            if not same and -10 <= gap <= 15:     # 發行人改名（VanEck、Invesco）：代號沒斷、價格也接得上
                same = 0.88 < sp[5] / head[4] < 1.14
            if same and -40 <= gap <= 75:
                chain.append(sp)
        got: dict[str, tuple[float, str]] = {}
        for i, (_, _, c, *_) in enumerate(chain):
            for d, sym, v, _n in raw[c]:
                if i and sym != s:
                    continue
                got.setdefault(prev(d), (v, c))
        out[s] = [(d, v, c) for d, (v, c) in sorted(got.items())]
    return out


# 已向發行人或新聞查證的分割：{代號: [[日期, 倍數]]}，優先於自動判斷
VERIFIED: dict[str, list] = {
    "SOXX": [["2026-11-05", 1 / 3]],      # iShares Form 497，2026-10：1 拆 3，11/5 生效
}

RATIOS = [1 / n for n in (2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 16, 20, 25, 30, 40, 50)] + \
         [n for n in range(2, 31)] + [35, 40, 45, 50, 60, 75, 80, 100] + [2 / 3, 3 / 4, 4 / 5, 1.5, 2.5, 0.4]


def clean(rows: list[tuple[str, float, str]], lev: float | None = None) -> list[tuple[str, float, str]]:
    """拿掉離譜值：一到三筆連續價格與前後都差 35% 以上，而前後彼此接近。"""
    rows = [r for i, r in enumerate(rows) if not (
        0 < i < len(rows) - 1 and (r[1] < 0.06 * min(rows[i - 1][1], rows[i + 1][1]) or r[1] > 16 * max(rows[i - 1][1], rows[i + 1][1])))]
    if lev is None and len(rows) > 3 and not 0.6 < rows[1][1] / rows[0][1] < 1.7 and 0.8 < rows[2][1] / rows[1][1] < 1.25:
        rows = rows[1:]                            # 掛牌第一天常是 25 元或 1 元的佔位數字
    bad = set()
    n = len(rows)
    for i in range(1, n - 1):
        if i in bad:
            continue
        a = rows[i - 1][1]
        if 0.65 < rows[i][1] / a < 1.5:
            continue
        for w in (1, 2, 3):
            if i + w < n and abs(a / rows[i + w][1] - 1) < 0.15 and \
                    all(not 0.65 < rows[j][1] / a < 1.5 for j in range(i, i + w)):
                bad.update(range(i, i + w))
                break
    return [r for i, r in enumerate(rows) if i not in bad]


def snap(x: float) -> float:
    return min(RATIOS, key=lambda k: abs(k / x - 1))


def splits(rows: list[tuple[str, float, str]], monthly: dict[str, float], lev: float | None,
           single: bool = False) -> tuple[list, list]:
    """回 (分割清單 [日期, 價格倍數], 無法確認的斷層 [前一日, 後一日, 倍數])。

    倍數是新價 ÷ 舊價：1 拆 2 是 0.5，10 併 1 是 10。
    有當月 N-PORT 總報酬時以它為準；沒有時，反向分割看 CUSIP 是否更換，
    一般 ETF 一天不可能腰斬或翻倍，也視為分割；槓桿型分不出來的列為斷層。
    """
    found, unsure = [], []
    jumps = []
    for (d0, p0, c0), (d1, p1, c1) in zip(rows, rows[1:]):
        r = p1 / p0
        gap = (date.fromisoformat(d1) - date.fromisoformat(d0)).days
        if 0.72 < r < 1.38:
            continue
        k = snap(r)
        jumps.append((d0, d1, r, k, c0 != c1, gap))
    last = {}
    for d, p, _ in rows:
        last[d[:7]] = p
    for d0, d1, r, k, recusip, gap in jumps:
        m = d1[:7]
        y, mo = int(m[:4]), int(m[5:])
        pm = f"{y - (mo == 1)}-{(mo - 2) % 12 + 1:02d}"
        ret = monthly.get(m)
        near = abs(r / k - 1)
        if ret is not None and pm in last and m in last and d0[:7] >= pm:
            q = (last[m] / last[pm]) / (1 + ret / 100)
            others = 1.0
            for a0, a1, _, ak, _, _ in jumps:
                if a1[:7] == m and a1 != d1:
                    others *= ak if ak else 1
            exact = snap(q / others) if 0.005 < q / others < 150 else k
            if not 0.72 < q / others < 1.38 and abs(exact / r - 1) < 0.35:
                found.append([d1, exact])             # 倍數以官方月報酬推回，較不受當天漲跌影響
            elif abs(q / k - 1) < 0.3:
                found.append([d1, k])
            elif 0.72 < q < 1.38:
                pass                                # 真的漲跌這麼多
            elif near < 0.06 and (r < 0.28 or r > 3.5):
                found.append([d1, k])
            else:
                unsure.append([d0, d1, round(r, 4)])
        elif recusip and near < 0.25 and (r > 1.38 or near < 0.1):
            found.append([d1, k])
        elif lev is None:
            if near < 0.12 and gap <= 12 and (r < 0.6 or r > 1.8):
                found.append([d1, k])
            elif gap <= 12 and (r < 0.6 or r > 1.7):
                unsure.append([d0, d1, round(r, 4)])
        elif near < 0.1 and (r < 0.28 or r > 3.5):
            found.append([d1, k])
        elif single:
            # 單一個股槓桿：一天腰斬可能是真的。剛好接近 1/2、1/3 才列為分不清，其餘當真實漲跌
            if gap <= 12 and r < 0.6 and near < 0.05 and k in (0.5, 1 / 3):
                unsure.append([d0, d1, round(r, 4)])
        elif near < 0.1 and (r < 0.6 or r > 1.8) and not "2020-02-20" <= d1 <= "2020-04-10":
            found.append([d1, k])
    return found, unsure


def adjust(rows, sp):
    """把分割前的價格換算成現在的單位。"""
    out = []
    for d, p, _ in rows:
        f = 1.0
        for day, k in sp:
            if d < day:
                f *= k
        out.append((d, p * f))
    return out
