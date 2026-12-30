"""轉型觀察名單：說了要做新業務的公司，現在走到哪一步。只用站上已保存的資料，不另外連網。

輸入
  docs/data/latest.json                       代號、名稱、市場、產業、市值（元）
  docs/data/research/captain|ryza/<c>.json    法說會重點的「新領域」、興櫃新登錄調查的 expansion
  docs/data/fin_history/<c>.json              季毛利率／營業利益率（%）、月營收（千元）
  docs/data/operating_latest.json、operating/ 合約負債與單季營收（元）
  docs/data/kline/、docs/data/invest/         收盤價、配股與減資、加權指數
  docs/data/tags.json                         人工業務標籤（找同族群）
  docs/data/tags_new_areas.json                新領域提到哪些題材（build_tags.py 依主題字典比對的結果）
  scripts/shift_labels.json                   人工判斷（只讀，程式不改寫）
輸出 docs/data/shift.json

範圍
  主要名單（core）：以前毛利率 30% 以下、最近四季毛利率 45% 以下、最近四季營收 5 億以上，不含建材營造和航運。
             生技醫療只要最近四季營收 1 億以上。
  全部公司  不套上面的條件（金融保險都不收）。頁面預設看主要名單。

階段（一家公司只放在走得最遠的那一格）
  said       說了：新領域提到題材字典裡的題材，或寫到轉型、跨足、切入、併購、試產、送樣這類字；
             都沒有就逐句看，扣掉「沒有提到新領域」、原料與報價、擴廠設點、處分資產、財務數字這幾類句子，
             還有剩才算。生技醫療只要新領域有內容就算。
  proof      有證據：說了，而且下面三項至少兩項成立
             營收    最近三個月營收合計年增 20% 以上（生技 25%）
             毛利率  最新一季比去年同季高 2 個百分點以上，而且前一季也比去年同季高 1 個百分點以上
                     （生技只看最新一季，高 3 個百分點以上）
                     去年同季毛利率是負的時候，改和截至去年同季的 12 季中位數比（中位數也是負的就當 0），
                     不然只是從虧損恢復原狀，也會算成大幅進步
             合約負債 年增 50% 以上，而且金額有最近四季營收的 3% 以上
  confirmed  毛利率已確認：說了，最近四季毛利率（依營收加權）比以前高 10 個百分點以上，
             而且最近 8 季至少 6 季比以前高 6 個百分點以上。
             以前的毛利率＝最近 8 季以前，連續 12 季毛利率中位數的最低值（至少 10 季有資料）。
             生技醫療改用半年看：以前 40% 以下、現在 40% 以上、高 15 個百分點以上，最近 4 個半年都比以前高
             9 個百分點以上，也高過更早的最高點，毛利金額有以前的 1.5 倍；至少要有 7 個半年的資料。
             以前＝最近 4 個半年以前，連續 4 個半年中位數的最低值。
  faded      確認後轉弱：符合 confirmed，但最新一季毛利率比去年同季低超過 5 個百分點，或營業利益是負的。

換季：每家用自己最新公布的一季。落後全市場最新季超過一季的，財報條件不採計（stale）。
股價：配股、減資、面額變更已還原，不含現金股息；大盤用加權指數，同樣不含股息。
判斷：程式分不出漲價和真的轉型。人工判斷只來自 shift_labels.json；同族群毛利率一起上升的，另外標
  「同業齊漲」提醒可能是景氣（生技醫療不看這項），其他是「待判斷」。程式不會自動寫成轉型。
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

import shares
import taiex
from build_performance import shift_months
from build_screener import finite, latest_quarter, q_index, q_label
from util import DATA_DIR, ROOT, log, now_taipei, read_json, write_json

LABELS = ROOT / "scripts" / "shift_labels.json"
UNJUDGED, PEERS = "待判斷", "同業齊漲"
BIO = "生技醫療業"
SKIP = ("金融", "保險", "證券")
NARROW = ("建材", "航運")   # 毛利率跟著建案和運價走，只放在「全部公司」
WORDS = re.compile("轉型|跨足|跨入|跨界|切入|踏入|進軍|新事業|新業務|第二成長|第二曲線|新產品線|併購|收購|試產|試量產|送樣")
NEW = re.compile("新(?:產品|事業|業務|領域|應用|市場|客戶|機種|材料|技術|製程|平台|品牌)|拓展|延伸|擴展至|開發|轉向|轉換|多角化")
NONE = re.compile("未提|未介紹|未揭露|無新|僅列|內容較少|圖片")
OTHER = re.compile("既有|原料|鎖價|轉嫁|匯率|關稅|擴建|擴產|產能|建廠|新廠|廠區|據點|基地|出租|出售|處分|資產活化|都更|危老|建案|毛利率|淨利|每股")
CITE = re.compile(r"（(?:p\.?\s*\d[^（）]*|法說彙整)）")   # 簡報頁碼與出處
EMPTY = re.compile(r"^\s*(?:未提及|無資料|簡報未提|（簡報未揭露）|無明確|雲端無法說簡報|未揭露|$)")

REV_YOY, REV_YOY_BIO = 20.0, 25.0
GM_YOY, GM_YOY_PREV, GM_YOY_BIO = 2.0, 1.0, 3.0
CON_YOY, CON_SHARE = 50.0, 3.0
FIRST = q_index("2013Q1")   # 站上利潤率歷史的第一季
BASE, BASE_MIN, RECENT, HOLD_MIN, HOLD_OVER, RISE = 12, 10, 8, 6, 6.0, 10.0
CORE_REV, CORE_REV_BIO, CORE_OLD, CORE_NOW = 500_000, 100_000, 30.0, 45.0   # 營收單位千元
HALVES_MIN, HALF_BASE, HALF_HOLD, BIO_OLD, BIO_NOW, BIO_RISE, BIO_OVER = 7, 4, 4, 40.0, 40.0, 15.0, 9.0
BIO_REV, BIO_SMALL, BIO_GP = 100_000, 30_000, 1.5
FADE_GM = -5.0
MONTHS = (6, 12, 24)
HOT = 60.0
PEER_MIN, PEER_RISE = 5, 5.0   # 同標籤至少 5 家，毛利率年增減的中位數高 5 個百分點以上


def month_add(ym: str, n: int) -> str:
    y, m = divmod(int(ym[:4]) * 12 + int(ym[5:]) - 1 + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def revenue_yoy(rev: dict, newest: str) -> tuple[float, str] | None:
    """最近三個月營收合計的年增率；公司最新月份落後全市場超過一個月就不算。"""
    have = [k for k, v in rev.items() if finite(v)]
    if not have or max(have) < month_add(newest, -1):
        return None
    last = max(have)
    now = [rev.get(month_add(last, -k)) for k in range(3)]
    ago = [rev.get(month_add(last, -k - 12)) for k in range(3)]
    if not all(map(finite, now + ago)) or sum(ago) <= 0:
        return None
    return (sum(now) / sum(ago) - 1) * 100, last


def margins(fin: dict) -> tuple[dict, dict]:
    gm, om = {}, {}
    for label, row in (fin.get("margin") or {}).items():
        i = q_index(label)
        if i is None or not isinstance(row, list):
            continue
        if row and finite(row[0]):
            gm[i] = float(row[0])
        if len(row) > 1 and finite(row[1]):
            om[i] = float(row[1])
    return gm, om


def quarter_revenue(rev: dict) -> dict[int, float]:
    """月營收加總成季營收（千元），三個月都有才算"""
    out = {}
    for y in {k[:4] for k in rev}:
        for k in range(4):
            v = [rev.get(f"{y}-{m:02d}") for m in range(3 * k + 1, 3 * k + 4)]
            if all(map(finite, v)):
                out[q_index(f"{y}Q{k + 1}")] = sum(v)
    return out


def recent_margin(gm: dict, sales: dict, last: int) -> float | None:
    """最近四季毛利率，依營收加權"""
    qs = [i for i in range(last - 3, last + 1) if i in gm and sales.get(i, 0) > 0]
    return sum(gm[i] * sales[i] for i in qs) / sum(sales[i] for i in qs) if qs else None


def old_margin(gm: dict, last: int) -> tuple[float, int, int] | None:
    """(以前的毛利率, 基期第一季, 最後一季)：最近 8 季以前，連續 12 季（至少 10 季有資料）中位數的最低值"""
    best = None
    for s in range(max(min(gm, default=last) - (BASE - BASE_MIN), FIRST), last - RECENT - BASE + 2):
        v = {i: gm[i] for i in range(s, s + BASE) if i in gm}
        if len(v) >= BASE_MIN:
            med = statistics.median(v.values())
            if best is None or med < best[0]:
                best = (med, min(v), max(v))
    return best


def in_core(bio: bool, industry: str, sold: float | None, old: tuple | None, now: float | None) -> bool:
    """主要名單：原本毛利率低、現在還沒到高毛利的公司，營收夠大；生技醫療只看營收"""
    if sold is None or sold < (CORE_REV_BIO if bio else CORE_REV):
        return False
    return bio or (not any(w in industry for w in NARROW) and old is not None and old[0] <= CORE_OLD and now is not None and now < CORE_NOW)


def confirm(gm: dict, base: tuple | None, now: float | None, last: int) -> dict | None:
    """毛利率是不是已經確認換了一個水準；不是就回傳 None。"""
    if base is None or now is None or now < base[0] + RISE:
        return None
    if sum(gm[i] >= base[0] + HOLD_OVER for i in range(last - RECENT + 1, last + 1) if i in gm) < HOLD_MIN:
        return None
    return {"old": round(base[0], 2), "from": q_label(base[1]), "to": q_label(base[2]), "now": round(now, 2)}


def halves(gm: dict, sales: dict, last: int) -> tuple[dict, dict]:
    """(半年毛利率, 半年營收)。只有半年報的公司，第二、四季那一格就是半年的數字；最新半年只有第一季時先用那一季"""
    g, r = {}, {}
    for h in {i // 2 for i in gm}:
        a, b = 2 * h, 2 * h + 1
        x, y = sales.get(a), sales.get(b)
        if x is not None or y is not None:
            r[h] = (x or 0) + (y or 0)
        if a in gm and b in gm and x is not None and y is not None and x + y > 0:
            g[h] = (gm[a] * x + gm[b] * y) / (x + y)
        elif b in gm:
            g[h] = gm[b]
        elif a == last:
            g[h] = gm[a]
    return g, r


def half_label(h: int) -> str:
    return q_label(2 * h)[:4] + ("上半年" if h % 2 == 0 else "下半年")


def confirm_bio(gm: dict, sales: dict, last: int) -> dict | None:
    """生技醫療用半年看：營收小、常只公布半年報，單季跳動太大"""
    g, r = halves(gm, sales, last)
    order = sorted(g)
    early = order[:-HALF_HOLD]
    if len(order) < HALVES_MIN or len(early) < HALF_BASE:
        return None
    if sum(i in gm for i in range(last - RECENT + 1, last + 1)) > 4:
        now = recent_margin(gm, sales, last)
        year = [sales.get(i) for i in range(last - 3, last + 1)]
        sold = sum(year) if all(v is not None for v in year) else None
    else:
        two = [h for h in order[-2:] if r.get(h, 0) > 0]
        sold = sum(r[h] for h in two)
        now = sum(g[h] * r[h] for h in two) / sold if sold else None
    if now is None or sold is None or sold < BIO_REV:
        return None
    old, at = min((statistics.median(g[h] for h in early[k:k + HALF_BASE]), k) for k in range(len(early) - HALF_BASE + 1))
    base = early[at:at + HALF_BASE]
    peak = max((g[h] for h in order if h < base[-1] and r.get(h, 0) >= BIO_SMALL), default=None)
    profit = [g[h] * r[h] / 100 for h in base if h in r]
    before = sum(profit) / len(profit) * 2 if profit else 0
    if (old > BIO_OLD or now < BIO_NOW or now < old + BIO_RISE or (peak is not None and now <= peak)
            or any(g[h] < old + BIO_OVER for h in order[-HALF_HOLD:])
            or (before > 0 and now * sold / 100 < BIO_GP * before)):
        return None
    return {"old": round(old, 2), "from": half_label(base[0]), "to": half_label(base[-1]), "now": round(now, 2)}


def weaker(gm: dict, om: dict, last: int) -> list[str]:
    """確認後轉弱的原因"""
    out = []
    if last in gm and last - 4 in gm and gm[last] - gm[last - 4] < FADE_GM:
        out.append("gm")
    if om.get(last) is not None and om[last] < 0:
        out.append("op")
    return out


def contract(row: dict | None, periods: dict) -> tuple[float, float, str] | None:
    """(年增 %, 占最近四季營收 %, 期別)；流動優先，沒有就用總額。"""
    for key in ("contractCurrent", "contractTotal"):
        amount, q = (row or {}).get(key), (row or {}).get(key + "Period")
        yoy = ((row or {}).get(key + "Change") or {}).get("yoy")
        end = q_index(q or "")
        if not finite(amount) or not finite(yoy) or end is None:
            continue
        rev = [(periods.get(q_label(i)) or {}).get("revenue") for i in range(end - 3, end + 1)]
        if all(map(finite, rev)) and sum(rev) > 0:
            return yoy, amount / sum(rev) * 100, q
    return None


def tidy(text: str) -> str:
    """拿掉簡報頁碼與出處；註明是推論的要留著"""
    return CITE.sub(lambda m: "（推論）" if "推論" in m[0] else "", text).strip()


def said(text: str, themes: list[str], bio: bool) -> bool:
    """有沒有真的在講新業務：題材或轉型類字眼直接算；其他逐句看，
    扣掉「沒有提到新領域」、原料與報價、擴廠設點、處分資產、財務數字這幾類句子，還有剩才算"""
    if not text or EMPTY.match(text):
        return False
    if bio or themes or WORDS.search(text):
        return True
    if NONE.search(text) and len(text) < 80:
        return False
    lines = [re.sub("（[^（）]*）", "", x).strip() for x in re.split("[；。\n]", tidy(text))]
    return any(len(x) >= 8 and not NONE.search(x) and (NEW.search(x) or not OTHER.search(x)) for x in lines)


def returns(rows: list[tuple[str, float]], events: list[tuple[str, float]], asof: date) -> dict:
    """各期間漲跌幅（%），配股、減資、面額變更已還原；基準日往前 31 天內沒有成交就不算。"""
    if not rows or date.fromisoformat(rows[-1][0]) < asof - timedelta(days=31):
        return {}
    out = {}
    for m in MONTHS:
        day = shift_months(asof, -m)
        base = next((x for x in reversed(rows) if x[0] <= day.isoformat()), None)
        if base is None or not base[1] or date.fromisoformat(base[0]) < day - timedelta(days=31):
            continue
        times = 1.0
        for d, f in events:
            if base[0] < d <= rows[-1][0]:
                times *= f
        out[str(m)] = round((rows[-1][1] * times / base[1] - 1) * 100, 1)
    return out


def price_group(year: float | None, index: float | None) -> str | None:
    """behind 一年沒贏大盤；ahead 贏大盤但不到 60%；hot 一年已漲 60% 以上"""
    if year is None or index is None:
        return None
    return "behind" if year <= index else "hot" if year >= HOT else "ahead"


def judge(code: str, book: dict, together: bool) -> dict:
    hit = (book.get("marks") or {}).get(code) or {}
    if hit.get("mark") in (book.get("choices") or []):
        out = {"mark": hit["mark"], "by": "人工", "checked": hit.get("checked") is True}
        if hit.get("why"):
            out["why"] = str(hit["why"])
        return out
    return {"mark": PEERS if together else UNJUDGED, "by": "自動", "checked": False}


def peers_up(codes, tags: dict, gm_yoy: dict[str, float]) -> dict[str, list]:
    """{代號: [標籤, 家數, 中位數]}：同一個業務標籤的公司毛利率一起上升"""
    groups = defaultdict(list)
    for c, v in gm_yoy.items():
        for t in tags.get(c) or []:
            groups[t].append(v)
    up = {t: statistics.median(v) for t, v in groups.items() if len(v) >= PEER_MIN and statistics.median(v) >= PEER_RISE}
    out = {}
    for c in codes:
        hits = [t for t in tags.get(c) or [] if t in up]
        if hits:
            t = max(hits, key=lambda x: up[x])
            out[c] = [t, len(groups[t]), round(up[t], 1)]
    return out


def gm_change(gm: dict, q: int) -> tuple[float, bool] | None:
    """(毛利率比去年同季增減幾個百分點, 去年同季是不是負的)；負的時候改和截至去年同季的 12 季中位數比，最低當 0"""
    if q not in gm or q - 4 not in gm:
        return None
    base = gm[q - 4]
    if base >= 0:
        return gm[q] - base, False
    return gm[q] - max(0.0, statistics.median(gm[k] for k in range(q - 3 - BASE, q - 3) if k in gm)), True


def stage_of(bio: bool, rev, gm, con, done: dict | None) -> tuple[str, list[str]]:
    """gm 是 (最新季年增減, 前一季年增減)，缺的是 None"""
    proof = []
    if rev is not None and rev >= (REV_YOY_BIO if bio else REV_YOY):
        proof.append("rev")
    now, prev = gm
    if now is not None and (now >= GM_YOY_BIO if bio else now >= GM_YOY and prev is not None and prev >= GM_YOY_PREV):
        proof.append("gm")
    if con is not None and con[0] >= CON_YOY and con[1] >= CON_SHARE:
        proof.append("con")
    if done:
        return ("faded" if done["faded"] else "confirmed"), proof
    return ("proof" if len(proof) >= 2 else "said"), proof


def newest(per_company) -> str | None:
    """多數公司已公布的那一期，避免少數提早公布的公司把基準往前推"""
    counts = Counter(x for x in per_company if x)
    return max(counts, key=lambda k: (counts[k], k)) if counts else None


def research_text(code: str) -> tuple[str, str]:
    """(新領域全文, 顯示用的短句)"""
    a = read_json(DATA_DIR / "research" / "captain" / f"{code}.json", {}) or {}
    text = str(a.get("新領域") or "")
    if text and not EMPTY.match(text):
        return text, str(a.get("新領域摘要") or "") or text
    b = str((read_json(DATA_DIR / "research" / "ryza" / f"{code}.json", {}) or {}).get("expansion") or "")
    return b, b


def main() -> int:
    rows = [r for r in read_json(DATA_DIR / "latest.json", []) or [] if not any(w in (r.get("i") or "") for w in SKIP)]
    if not rows:
        raise SystemExit("latest.json 沒有可用股票母體")
    book = read_json(LABELS, {}) or {}
    tags = read_json(DATA_DIR / "tags.json", {}) or {}
    op = (read_json(DATA_DIR / "operating_latest.json", {}) or {}).get("stocks") or {}
    events = shares.load_events()
    themes_of = defaultdict(list)
    for tag, v in ((read_json(DATA_DIR / "tags_new_areas.json", {}) or {}).get("themes") or {}).items():
        for m in v.get("members") or []:
            themes_of[m["code"]].append(tag)
    fins = {r["c"]: read_json(DATA_DIR / "fin_history" / f"{r['c']}.json", {}) or {} for r in rows}
    q_now = newest(latest_quarter(f.get("margin") or {}) for f in fins.values())
    m_now = newest(max((k for k, v in (f.get("rev") or {}).items() if finite(v)), default=None) for f in fins.values())
    if not q_now or not m_now:
        raise SystemExit("沒有可用的營收或利潤率歷史")

    index = {d: v[0] for d, v in taiex.unpack(read_json(taiex.OUT, None)).items()}
    asof = date.fromisoformat((read_json(DATA_DIR / "invest" / "last.json", {}) or {}).get("asOf") or max(index))
    market = returns(sorted((d, v) for d, v in index.items() if d <= asof.isoformat()), [], asof)

    gm_yoy, weak_base, parsed = {}, set(), {}
    for r in rows:
        c = r["c"]
        gm, om = margins(fins[c])
        last = max(gm, default=None)
        fresh = last is not None and q_index(q_now) - last <= 1
        parsed[c] = (gm, om, last, fresh)
        change = gm_change(gm, last) if fresh else None
        if change:
            gm_yoy[c] = change[0]
            if change[1]:
                weak_base.add(c)
    together = peers_up([r["c"] for r in rows if r.get("i") != BIO], tags, gm_yoy)

    out = []
    for r in rows:
        c, bio = r["c"], r.get("i") == BIO
        text, short = research_text(c)
        themes = themes_of[c]
        if not said(text, themes, bio):
            continue
        gm, om, last, fresh = parsed[c]
        rev = revenue_yoy(fins[c].get("rev") or {}, m_now)
        now = gm_yoy.get(c)
        prev = (gm_change(gm, last - 1) or (None,))[0] if fresh else None
        con = contract(op.get(c), (read_json(DATA_DIR / "operating" / f"{c}.json", {}) or {}).get("periods") or {})
        if con and q_index(q_now) - q_index(con[2]) > 1:
            con = None
        # 超過正負 100% 的季毛利率多半是營收太小，不拿來算長期水準
        level = {k: v for k, v in gm.items() if abs(v) <= 100}
        sales = quarter_revenue(fins[c].get("rev") or {})
        base = now4 = sold = done = None
        if fresh:
            base, now4 = old_margin(level, last), recent_margin(level, sales, last)
            year = [sales.get(i) for i in range(last - 3, last + 1)]
            sold = sum(year) if all(v is not None for v in year) else None
            done = confirm_bio(level, sales, last) if bio else confirm(level, base, now4, last)
            if done:
                done["faded"] = weaker(gm, om, last)
        stage, proof = stage_of(bio, rev and rev[0], (now, prev), con, done)
        ret = returns(shares.closes(c), events.get(c, []), asof)
        item = {"c": c, "n": r.get("n"), "m": r.get("m"), "i": r.get("i"), "cap": r.get("cap"), "bio": bio,
                "core": in_core(bio, r.get("i") or "", sold, base, now4),
                "stage": stage, "proof": proof, "themes": themes, "text": tidy(short)[:160],
                "q": q_label(last) if last is not None else None,
                "gm": round(gm[last], 2) if last is not None else None,
                "gmYoy": round(now, 2) if now is not None else None,
                "gmYoyPrev": round(prev, 2) if prev is not None else None,
                "revYoy": round(rev[0], 1) if rev else None, "revTo": rev[1] if rev else None,
                "conYoy": round(con[0], 1) if con else None, "conShare": round(con[1], 1) if con else None,
                "ret": ret, "group": price_group(ret.get("12"), market.get("12")),
                **judge(c, book, c in together)}
        if last is not None and not fresh:
            item["stale"] = True
        if c in weak_base:
            item["gmAgo"] = round(gm[last - 4], 2)
        if done:
            item["done"] = done
        if item["mark"] == PEERS:
            item["peers"] = together[c]
        out.append(item)
    out.sort(key=lambda s: -(s["cap"] or 0))
    write_json(DATA_DIR / "shift.json", {
        "asOf": {"price": asof.isoformat(), "quarter": q_now, "revenue": m_now,
                 "builtAt": now_taipei().isoformat(timespec="seconds")},
        "total": len(rows), "index": market, "stocks": out}, compact=True)
    for name, flag in (("全市場", False), ("生技醫療", True)):
        for scope, rows_ in (("主要名單", [s for s in out if s["core"]]), ("全部公司", out)):
            n = Counter(s["stage"] for s in rows_ if s["bio"] is flag)
            log(f"轉型觀察名單 {name} {scope}：" + "、".join(f"{k} {n[k]}" for k in ("said", "proof", "confirmed", "faded")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
