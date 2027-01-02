"""美股 ETF 排行頁的資料：docs/data/us/etf/

    index.json        每檔 ETF 的名稱、分類、槓桿、費用率、規模、持股日期；分類表與說明
    px/YYYY-MM.json   每月一檔，原始收盤價（沒有還原分割）
    splits.json       分割與無法確認的價格斷層；前端用它還原
    tr/YYYY.json      N-PORT 申報的每月總報酬（含配息，淨值）
    d/XX.json         詳細資料：前十大持股、地區、資產型態、指數名稱、月線
    co.json           公司簡介（us_company_profiles.json 整理而來）

用法：python build_us_etf.py 原始資料夾
"""
from __future__ import annotations

import gzip
import html
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import us_etf_categories as C
import us_etf_prices as P
from us_etf_category_notes import NOTES
from util import DATA_DIR, log, now_taipei, read_json, write_json

OUT = DATA_DIR / "us" / "etf"
HERE = Path(__file__).resolve().parent
# 題材類：達到「門檻」就列入；夠格的不到 TOPIC_FILL 檔時，往下補到「最低」為止。至少要有兩家相關公司各占 1.5%。
TOPIC_MIN = {"生技醫療：療法與疾病": (8.0, 4.0), "新興題材：依持股判斷": (15.0, 6.0)}
TOPIC_FILL = 5
THEME = {"人工智慧與機器人", "半導體與硬體", "軟體與網路", "國防、太空與交通", "能源", "礦業與原物料股", "REITs 與不動產", "金融",
         "消費", "工業、公用與通訊", "加密貨幣與區塊鏈"}

ISSUERS = [
    (r"^ishares|^blackrock", "iShares（貝萊德）"), (r"^state street|^spdr|sector spdr", "道富 SPDR"), (r"^vanguard", "先鋒 Vanguard"),
    (r"^invesco", "景順 Invesco"), (r"^global x", "Global X"), (r"^first trust|^ft vest|^ft ", "First Trust"), (r"^vaneck", "VanEck"),
    (r"^ark |^ark", "方舟 ARK"), (r"^wisdomtree", "WisdomTree"), (r"^proshares", "ProShares"), (r"^direxion", "Direxion"),
    (r"^franklin", "富蘭克林 Franklin"), (r"^fidelity", "富達 Fidelity"), (r"^jpmorgan", "摩根 JPMorgan"), (r"^goldman", "高盛 Goldman Sachs"),
    (r"^schwab", "嘉信 Schwab"), (r"^dimensional", "Dimensional"), (r"^pimco", "PIMCO"), (r"^amplify", "Amplify"), (r"^defiance", "Defiance"),
    (r"^roundhill", "Roundhill"), (r"^kraneshares", "KraneShares"), (r"^pacer", "Pacer"), (r"^innovator", "Innovator"), (r"^yieldmax", "YieldMax"),
    (r"^graniteshares", "GraniteShares"), (r"^t-?rex|^rex", "REX Shares"), (r"^tradr", "Tradr"), (r"^leverage shares?", "Leverage Shares"), (r"^corgi", "Corgi"),
    (r"^themes", "Themes"), (r"^tema", "Tema"), (r"^sprott", "Sprott"), (r"^xtrackers", "Xtrackers（德銀 DWS）"), (r"^grayscale", "灰度 Grayscale"),
    (r"^bitwise", "Bitwise"), (r"^21shares|^ark 21", "21Shares"), (r"^microsectors", "MicroSectors"), (r"^virtus", "Virtus"), (r"^alps", "ALPS"),
    (r"^avantis", "Avantis"), (r"^t\. rowe", "普徠仕 T. Rowe Price"), (r"^nuveen", "Nuveen"), (r"^advisorshares", "AdvisorShares"), (r"^simplify", "Simplify"),
    (r"^capital group", "資本集團 Capital Group"), (r"^janus", "駿利亨德森 Janus Henderson"), (r"^pgim|^pgim", "PGIM"), (r"^allianzim", "AllianzIM"),
    (r"^bny", "紐約梅隆 BNY"), (r"^neuberger", "路博邁 Neuberger"), (r"^columbia", "Columbia"), (r"^harbor", "Harbor"), (r"^robo global", "ROBO Global"),
    (r"^tortoise", "Tortoise"), (r"^teucrium", "Teucrium"), (r"^united states", "USCF"), (r"^vistashares", "VistaShares"), (r"^tuttle", "Tuttle Capital"),
]
ISSUERS = [(re.compile(a, re.I), b) for a, b in ISSUERS]

COUNTRY = dict(US="美國", CN="中國", HK="香港", TW="台灣", JP="日本", KR="南韓", IN="印度", GB="英國", DE="德國", FR="法國", CH="瑞士", NL="荷蘭", CA="加拿大",
               AU="澳洲", SE="瑞典", DK="丹麥", NO="挪威", FI="芬蘭", ES="西班牙", IT="義大利", IE="愛爾蘭", IL="以色列", BR="巴西", MX="墨西哥", ZA="南非",
               SG="新加坡", TH="泰國", ID="印尼", MY="馬來西亞", PH="菲律賓", VN="越南", SA="沙烏地阿拉伯", AE="阿聯", QA="卡達", KW="科威特", TR="土耳其",
               PL="波蘭", GR="希臘", CL="智利", PE="秘魯", CO="哥倫比亞", AR="阿根廷", KY="開曼群島", BM="百慕達", LU="盧森堡", BE="比利時", AT="奧地利",
               PT="葡萄牙", NZ="紐西蘭", JE="澤西島", GG="根西島", KZ="哈薩克", UY="烏拉圭", PA="巴拿馬", PR="波多黎各", CZ="捷克", HU="匈牙利", LR="賴比瑞亞",
               MH="馬紹爾群島", MO="澳門", EG="埃及", CW="古拉索", SN="塞內加爾", ZM="尚比亞", MN="蒙古", VG="英屬維京群島", IM="曼島", GI="直布羅陀", XX="其他")
ASSET = dict(EC="股票", EP="特別股", DBT="債券", STIV="現金與短期投資", RF="投資公司與基金", ABS_MBS="不動產抵押債", ABS_CBDO="CLO／CDO", ABS_O="其他資產抵押債",
             LON="貸款", RE="不動產", DE="股權衍生品", DFE="外匯衍生品", DIR="利率衍生品", DCO="商品衍生品", DCR="信用衍生品", DO="其他衍生品", RA="附買回", COMM="商品", SN="結構型票券")
ASSET.update({"ABS-MBS": "不動產抵押債", "ABS-CBDO": "CLO／CDO", "ABS-O": "其他資產抵押債", "ABS-APCP": "資產抵押票據"})


def load(folder: Path, name: str, default=None):
    p = folder / f"{name}.json.gz"
    return json.load(gzip.open(p)) if p.exists() else ({} if default is None else default)


def issuer(name: str) -> str:
    for rx, zh in ISSUERS:
        if rx.search(name):
            return zh
    return ""


def tidy(name: str) -> str:
    n = re.sub(r"\s+", " ", name.replace("??", "").replace(" ?", "")).strip()
    n = re.sub(r"Common (Shares|Units)( of Beneficial Interest)? of ", "", n)
    return re.sub(r"(ETF|Fund) (ETV|Shares)$", r"\1", n)


def index_name(strategy: str, objective: str) -> str | None:
    """被動型 ETF 追蹤的指數名稱，直接取自公開說明書。"""
    for t in (objective, strategy):
        t = html.unescape(t or "").replace("’", "'")
        m = re.search(r"(?:performance|returns?|results|price)[^.]{0,120}? of (?:the |an index[^.]{0,40}called the )?([A-Z][\w&.,'’®™+/() -]{4,90}?(?:Index|Benchmark|Average|Composite)(?: \d+)?)\b", t)
        if m and not re.search(r"(?i)active|manage", m.group(1)):
            return re.sub(r"[®™]|\(.*?\)", "", m.group(1)).strip()
    return None


def company_id(h: dict, cusip: dict) -> tuple[str, str]:
    """(公司代碼, 顯示代號)。美國掛牌用代號；其他用 ISIN。"""
    isin = h.get("isin") or ""
    cu = h["c"] if re.fullmatch(r"[0-9A-Z]{9}", h.get("c") or "") and not set(h["c"]) <= {"0"} else (isin[2:11] if isin[:2] in ("US", "CA") else "")
    tk = (cusip.get(cu) or [""])[0]
    if tk and not re.fullmatch(r"[A-Z]{1,5}([./ -][A-Z]{1,2})?", tk):
        tk = ""
    if not tk and isin[:2] == "US":
        tk = h.get("tk", "") if re.fullmatch(r"[A-Z]{1,5}", h.get("tk", "")) else ""
    return (tk or isin or cu or re.sub(r"\W+", "", h["n"].upper())[:24]), tk


# 同一家公司的不同代碼（GOOG／GOOGL、原股 ISIN／美國掛牌代號）併成一個
ALIAS = json.loads((Path(__file__).resolve().parent / "us_company_alias.json").read_text())

TW_ADR = {"TSM": "2330", "UMC": "2303", "ASX": "3711", "CHT": "2412"}   # 台股在本站有自己的頁面，詳細頁會連過去


def holdings(f: dict, cusip: dict, n: int = 10) -> list[dict]:
    """前 n 大持股；衍生品與現金照列，但會標明型態。"""
    out = []
    rows = f["h"]
    if f.get("cat", {}).get("EC", 0) >= 50:      # 股票型：借券擔保品與現金不算持股
        rows = [h for h in rows if h["cat"] != "STIV" and not re.search(r"(?i)securit.* lending|collateral|money market|liquidity fund|cash manag", h["n"] + h["t"])]
    for h in rows[:n]:
        cid, tk = company_id(h, cusip)
        row = {"w": round(h["w"], 2), "n": h["n"] if h["n"] not in ("N/A", "") else h["t"], "k": h["cat"]}
        if h["cat"] in ("EC", "EP") and "dv" not in h:
            row["id"] = ALIAS.get(cid, cid)
        if tk:
            row["t"] = tk
        if h["cty"] not in ("US", "?", "N/A", ""):
            row["c"] = h["cty"]
        tw = re.match(r"TW000(\d{4})", h.get("isin") or "") or re.match(r"(\d{4})$", TW_ADR.get(tk, ""))
        if tw and "id" in row:
            row["tw"] = tw[1]
        if h.get("pf") == "Short" or h["w"] < 0:
            row["s"] = 1
        if h["cat"] not in ("EC",):
            row["d"] = h["t"][:70] if h["t"] != h["n"] else ""
        out.append({k: v for k, v in row.items() if v not in ("", None)})
    return out


def topic_exposure(f: dict, cusip: dict, topics: dict[str, list[str]]) -> dict[str, float]:
    acc: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for h in f["h"]:
        if h["cat"] == "EC" and "dv" not in h and h["w"] > 0:
            cid, _ = company_id(h, cusip)
            cid = ALIAS.get(cid, cid)
            for t in topics.get(cid, ()):
                acc[t][cid] += h["w"]
    return {t: sum(c.values()) for t, c in acc.items() if sum(w >= 1.5 for w in c.values()) >= 2}


def topic_cutoffs(cand: dict[tuple[str, str], list[float]]) -> dict[tuple[str, str], float]:
    out = {}
    for k, ws in cand.items():
        hi, lo = TOPIC_MIN[k[0]]
        ws = sorted(ws, reverse=True)
        n = sum(w >= hi for w in ws)
        out[k] = hi if n >= TOPIC_FILL else max(lo, ws[min(TOPIC_FILL, len(ws)) - 1])
    return out


def fix_order(rets: dict, ends: dict[str, dict[str, tuple[str, float]]], quarter: dict[str, int]) -> int:
    """少數發行公司把一季三個月的報酬順序報反。用股價對得出來的才對調，回對調次數。"""
    n = 0
    for t, m in rets.items():
        if t not in quarter or t not in ends:
            continue
        me = ends[t]
        real = {}
        for ym, (d, p) in me.items():
            q = int(ym[:4]) * 12 + int(ym[5:]) - 2
            prev = me.get(f"{q // 12}-{q % 12 + 1:02d}")
            if prev and int(d[8:]) >= 26 and int(prev[0][8:]) >= 26:
                real[ym] = (p / prev[1] - 1) * 100
        for ym in list(m):
            if int(ym[5:]) % 3 != quarter[t]:
                continue
            q = int(ym[:4]) * 12 + int(ym[5:]) - 1
            a, b = f"{(q - 2) // 12}-{(q - 2) % 12 + 1:02d}", ym
            if a not in m or (a not in real and b not in real):
                continue
            same = sum(abs(m[k] - real[k]) for k in (a, b) if k in real)
            swap = sum(abs(m[o] - real[k]) for k, o in ((a, b), (b, a)) if k in real)
            if same > 4 and swap < same * 0.35:
                m[a], m[b] = m[b], m[a]
                n += 1
    return n


def main() -> None:
    raw = Path(sys.argv[1])
    uni, rets, pro, cusip = (load(raw, n) for n in ("universe", "returns", "prospectus", "cusip"))
    hold = load(raw, "holdings")
    for k, v in load(raw, "latest").items():           # 較新的申報優先
        if v["d"] >= hold.get(k, {}).get("d", ""):
            hold[k] = v
        for cls, m in v.get("ret", {}).items():
            t = next((t for t in (k,) if t in uni), None) or CLASS.get(cls) or BYCLASS(uni).get(cls)
            if t:
                rets.setdefault(t, {}).update(m)
    topics = read_json(HERE / "us_company_topics.json", {})     # 公司 → [題材]
    profiles = read_json(HERE / "us_company_profiles.json", {})

    # ---- 價格 ----
    ser = P.load_ftd(raw, set(uni))
    log(f"有價格的 ETF：{len(ser)}")
    months: dict[str, dict] = {}
    splits, gaps, first, last_day, monthly, ends = {}, {}, {}, "", {}, {}
    for t, rows in ser.items():
        lev = C.leverage(uni[t]["n"])
        rows = P.clean(rows, lev)
        sp, un = P.splits(rows, rets.get(t, {}), lev, C.single_stock(uni[t]["n"]))
        if t in P.VERIFIED:
            days = {x[0] for x in P.VERIFIED[t]}
            sp = [x for x in sp if x[0] not in days] + P.VERIFIED[t]
            un = [x for x in un if x[1] not in days]
        if sp:
            splits[t] = [[d, round(k, 6)] for d, k in sorted(sp)]
        if un:
            gaps[t] = [[a, b] for a, b, _ in un]
        if not rows:
            continue
        first[t] = rows[0][0]
        last_day = max(last_day, rows[-1][0])
        for d, p, _ in rows:
            months.setdefault(d[:7], {}).setdefault(d, {})[t] = p
        me, en = {}, {}
        for d, p in P.adjust(rows, sp):
            me[d[:7]] = p
            en[d[:7]] = (d, p)
        monthly[t], ends[t] = me, en
    for m, days in months.items():
        ds = sorted(days)
        px = defaultdict(lambda: [None] * len(ds))
        for i, d in enumerate(ds):
            for t, p in days[d].items():
                px[t][i] = round(p, 2) if p >= 1 else round(p, 4)
        write_json(OUT / "px" / f"{m}.json", {"d": ds, "p": dict(sorted(px.items()))})
    write_json(OUT / "splits.json", {"s": dict(sorted(splits.items())), "g": dict(sorted(gaps.items()))})
    quarter = {t: int(f["d"][5:7]) % 3 for t, u in uni.items() for f in [hold.get(u.get("s")) or hold.get(t)] if f}
    log(f"月報酬順序對調 {fix_order(rets, ends, quarter)} 季")
    by_year: dict[str, dict] = defaultdict(lambda: defaultdict(lambda: [None] * 12))
    for t, m in rets.items():
        for ym, v in m.items():
            by_year[ym[:4]][t][int(ym[5:]) - 1] = round(v, 2)
    for y, obj in by_year.items():
        write_json(OUT / "tr" / f"{y}.json", dict(sorted(obj.items())))

    # ---- 分類 ----
    cats: dict[tuple[str, str], int] = {}
    def cat(g: str, c: str) -> int:
        return cats.setdefault((g, c), len(cats))
    for g, c, *_ in C.RULES:
        cat(g, c)
    etfs, shards = [], defaultdict(dict)
    cand: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)     # 題材 → [(相關公司占比, 第幾檔 ETF)]
    for t, u in sorted(uni.items()):
        f = hold.get(u.get("s")) or hold.get(t) or {}
        pr = pro.get(u.get("s"), {})
        name = tidy(u["n"])
        lev, single = C.leverage(name), C.single_stock(name)
        labels = [] if single else C.classify(name, pr.get("st", ""))
        if lev is not None:
            who = "單一個股" if single else "指數、產業與商品"
            labels.append(("槓桿與反向", f"{who}{'做多' if lev > 0 else '反向'}"))
        if not labels:
            kinds, us = f.get("cat", {}), f.get("cty", {}).get("US", 0)
            eq = kinds.get("EC", 0)
            debt = sum(v for k, v in kinds.items() if k in ("DBT", "LON") or k.startswith("ABS"))
            if eq >= 60:
                labels = [("其他", "其他美國股票" if us >= 70 else "其他國際與全球股票")]
            elif debt >= 50:
                labels = [("債券與現金", "綜合債券")]
            else:
                labels = [("其他", "其他策略與尚無持股資料")]
        groups = {g for g, _ in labels}
        if topics and f and lev is None and "選擇權收益與下檔保護" not in groups:
            exp = topic_exposure(f, cusip, topics)
            for top, w in exp.items():
                bio = top in BIO_TOPICS
                g = "生技醫療：療法與疾病" if bio else "新興題材：依持股判斷"
                if bio and "生技醫療" in groups or not bio and groups & THEME:
                    cand[(g, top)].append((w, len(etfs)))
        ids = list(dict.fromkeys(cat(g, c) for g, c in labels))
        fee = next((v[0] for k in ("net", "exp") for v in [pr.get(k, {}).get(u.get("k")) or next(iter(pr.get(k, {}).values()), None)] if v), None)
        row = {"t": t, "n": name, "i": issuer(name), "c": ids, "f": first.get(t)}
        if lev is not None:
            row["l"] = lev
            if single:
                row["s1"] = 1
        if fee:
            row["e"] = round(fee * 100, 2)
        if f:
            row["a"] = round(f["net"] / 1e6, 1)
            row["h"] = f["d"]
        etfs.append({k: v for k, v in row.items() if v not in (None, "")})
        det: dict = {}
        if f:
            det = {"h": holdings(f, cusip), "hd": f["d"], "n": f.get("n"),
                   "cty": [[COUNTRY.get(k, k), round(v, 1)] for k, v in sorted(f.get("cty", {}).items(), key=lambda x: -x[1])[:5] if v >= 1],
                   "ast": [[ASSET.get(k, k), round(v, 1)] for k, v in sorted(f.get("cat", {}).items(), key=lambda x: -abs(x[1]))[:4] if abs(v) >= 1]}
            acc = f["a"].replace("-", "")
            if u.get("cik") or f.get("cik"):
                det["src"] = f"https://www.sec.gov/Archives/edgar/data/{f.get('cik') or u['cik']}/{acc}/"
        ix = index_name(pr.get("st", ""), pr.get("ob", ""))
        if ix:
            det["ix"] = ix
        if re.search(r"(?i)actively[- ]managed", pr.get("st", "")[:1500]):
            det["act"] = 1
        if pr.get("inc"):
            det["inc"] = pr["inc"]
        if pr.get("fd"):
            det["pd"] = pr["fd"]
        me = monthly.get(t, {})
        if len(me) > 2:
            ks = sorted(me)[-120:]
            a, b = ks[0], ks[-1]
            n = (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:]) + 1
            line = []
            for i in range(n):
                q = int(a[:4]) * 12 + int(a[5:]) - 1 + i
                v = me.get(f"{q // 12}-{q % 12 + 1:02d}")
                line.append(float(f"{v:.5g}") if v is not None else None)
            det["ml"] = [a, line]
        shards[t[:2]][t] = det
    cut = topic_cutoffs({k: [w for w, _ in v] for k, v in cand.items()})
    for (g, top), v in sorted(cand.items(), key=lambda x: -len(x[1])):
        for w, n in v:
            if w >= cut[(g, top)]:
                i = cat(g, top)
                etfs[n]["c"].append(i)
                etfs[n].setdefault("x", {})[i] = round(w, 1)
    for top in BIO_TOPICS if topics else ():       # 沒有 ETF 達到最低比重的也留著，頁面會說目前沒有
        if top != "聽力與耳科":
            cat("生技醫療：療法與疾病", top)
    for k, v in shards.items():
        write_json(OUT / "d" / f"{k}.json", v)

    cover = defaultdict(int)
    for m in rets.values():
        for ym in m:
            cover[ym] += 1
    tr_to = max(ym for ym, c in cover.items() if c >= 0.8 * max(cover.values()))   # 至少八成基金申報到的月份
    order = sorted(cats.items(), key=lambda x: x[1])
    missing = [f"{g}/{c}" for (g, c), _ in order if c not in NOTES]
    if missing:
        log("還沒有說明的分類：" + "、".join(missing))
    write_json(OUT / "index.json", {
        "updatedAt": now_taipei().strftime("%Y-%m-%dT%H:%M:%S"), "to": last_day, "file": (raw / "ftd_last.txt").read_text().strip() if (raw / "ftd_last.txt").exists() else "", "from": min(months) + "-01",
        "months": sorted(months), "days": P.trading_days(min(first.values()), last_day)[-800:],
        "trTo": tr_to, "trYears": sorted(by_year),
        "holdings": [min(f["d"] for f in hold.values()), max(f["d"] for f in hold.values())],
        "cats": [{"g": g, "c": c, "d": NOTES.get(c, "")} for (g, c), _ in order], "etfs": etfs,
    })
    used: set[str] = {h["id"] for s in shards.values() for d in s.values() for h in d.get("h", []) if "id" in h}
    write_json(OUT / "co.json", {k: v for k, v in profiles.items() if k in used})
    count: dict[str, int] = defaultdict(int)
    names = {}
    for s in shards.values():
        for d in s.values():
            for h in d.get("h", []):
                if "id" in h:
                    count[h["id"]] += 1
                    names[h["id"]] = h["n"]
    # 還沒有中文簡介的公司，依出現在幾檔 ETF 的前十大排序，給補簡介的人看
    write_json(OUT / "co_todo.json", [[k, names[k], n] for k, n in sorted(count.items(), key=lambda x: (-x[1], x[0])) if k not in profiles])
    log(f"ETF {len(etfs)}、分類 {len(order)}、價格到 {last_day}、分割 {sum(map(len, splits.values()))}、斷層 {sum(map(len, gaps.values()))}、"
        f"前十大公司 {len(used)}、有簡介 {sum(1 for k in used if k in profiles)}")


CLASS: dict[str, str] = {}


def BYCLASS(uni: dict) -> dict[str, str]:  # noqa: N802
    if not CLASS:
        CLASS.update({u["k"]: t for t, u in uni.items() if "k" in u})
    return CLASS


try:
    from us_company_sources import TOPICS as BIO_TOPICS
except ImportError:
    BIO_TOPICS = {}

if __name__ == "__main__":
    main()
