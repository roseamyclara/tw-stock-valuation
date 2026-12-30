"""集團／入股／共同人物標籤：把全市場公司依官方申報的持股與董監分類。

    python relations.py pack <relations_raw 目錄>   把抓回來的原始表格整理成 docs/data/relations/*.json
    python relations.py build                        產生 docs/data/relation_tags.json 與 docs/data/relations/links.json

資料來源（全部是公司自己依法申報的資料；每一筆關聯都記來源與日期）
    insiders   證交所／櫃買 OpenAPI「董監事持股餘額明細」（每月；含持股一成以上大股東）
    investees  公開資訊觀測站 iXBRL 財報「合併子公司」「被投資公司」表（季報；興櫃為半年報）
    holders    年報「持股前十名股東」表（每年股東會前申報一次）
    scripts/relation_groups.json  集團名稱與出處、只有媒體報導的關聯（人工整理，和官方申報分開標示）
    scripts/relation_funds.json   國發基金季報的直接投資名單、台杉各號水牛基金查得到的投資（人工整理，每筆附出處與日期）

規則
    入股：投資方必須是上市、上櫃或興櫃公司（含它持股過半或列入合併報表的子公司），持股 5% 以上，或持股 1% 以上且有董監席次。
          銀行、保險、證券等金融業的持股多半是理財或承銷，要 20% 以上才算；基金、保管專戶、政府基金、創投都不算。
          同一家未上市公司在兩檔以上各持有 5% 以上，這幾檔也標（只出現在一檔的多半是經營者自己的投資公司，不標）。
    基金：國發基金和台杉各號水牛基金直接投資的公司都標，沒有持股門檻，每檔基金各一個標籤。國發基金透過創投間接投資的不標；
          查得到投資紀錄、查不到現在是否還持有的，標成「○○（曾投資）」；公司自己說有投資、基金名單沒有的，標成「○○（公司自述）」。
    集團：名稱與核心公司列在 relation_groups.json；成員由官方持股算出來——集團內公司與集團投資公司合計持股
          20% 以上，或 5% 以上且由集團派任董事長；本身是另一個集團核心的公司不併入。
    人物：同一人在兩家以上是董事長或持股 5% 以上（只當總經理的不算）；同名不算數，兩家公司之間要另有
          官方可查的關聯（互相持股、共同法人股東或同一法人的代表人）才認定是同一人。
不收親屬關係或其他個人資料。
"""
from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

from util import DATA_DIR, log, read_json

REL_DIR = DATA_DIR / "relations"
GROUPS_PATH = Path(__file__).resolve().parent / "relation_groups.json"
FUNDS_PATH = GROUPS_PATH.with_name("relation_funds.json")
STAKE_MIN = 5.0          # 入股：持股門檻
STAKE_SEAT_MIN = 1.0     # 有董監席次時的門檻
STAKE_FIN_MIN = 20.0     # 投資方是金融業時的門檻
GROUP_MIN = 20.0
PERSON_MIN = 5.0

FUND = re.compile(
    r"基金|專戶|託管|保管|信託|受託|勞工|勞退|退撫|郵政|郵局|國發|財政部|國庫|經濟部|交通部|政府|公庫|ETF|指數|投資組合"
    r"|銀行.*(投資|客戶)|證券.*客戶|集中保管|員工|庫藏|退休|退除役|農業部|縣|市政|農會|工會"
)
VC = re.compile(r"創業投資|創投|創新投資|私募股權|有限合夥|CAPITAL|VENTURE", re.I)
CORP = re.compile(
    r"公司|商|法人|基金會|銀行|合夥|事業|集團|協會|大學|LTD|LIMITED|INC|CORP|CO\.|LLC|B\.?V\.?|S\.?A\.?$|HOLDING|PTE|PTY|GMBH|GROUP|FUND|TRUST|\(股\)", re.I)


# ---------------------------------------------------------------- 名稱正規化

def nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", html.unescape(s or ""))


def tidy(s: str) -> str:
    """顯示用：半形、去掉多餘空白（英文字之間保留一格）、代表人尾巴拿掉。"""
    s = re.sub(r"\s+", " ", nfkc(s)).strip()
    s = re.sub(r"(?<=[^\x00-\x7f]) (?=[^\x00-\x7f])", "", s)
    s = re.split(r"(?:法定|法人)?(?:代表人|負責人|代表|董事長|受託人)\s*[::]", s)[0]
    s = re.sub(r"[((]?(?:法定|法人)?代表人[))]?$", "", s)
    s = re.sub(r"(公司){2,}$", "公司", s)
    s = s.replace("又又", "双").replace("(南犬)", "献")   # 官方檔案把罕用字拆開寫
    s = re.sub(r"[((]\s*$", "", s)       # 「○○股份有限公司(」：括號註記被切到下一格
    return s.strip(" -－*,、")


def key(s: str) -> str:
    """比對用：台臺同、去掉括號註記與公司組織字樣。"""
    s = tidy(s).upper()
    s = re.sub(r"\((?:股|有)\)", "", s)
    s = re.sub(r"\([^()]*\)", " ", s)
    s = re.sub(r"[((].*$", "", s) if s.count("(") > s.count(")") else s
    s = s.strip().replace("臺", "台").replace("份有限公司", "份有限公司")
    s = re.sub(r"股份有限公司|有限公司|股份公司|公司$|\(股\)公司|\(股\)", "", s)
    s = re.sub(r"(?<=[一-鿿]{4})股(?:份(?:有限?)?)?$", "", s)      # 表格換行被切斷的「○○投資股」
    s = re.sub(r"\b(?:CO|LTD|LIMITED|INC|CORP|CORPORATION|COMPANY|PTY|PTE|LLC|PLC)\b", "", s) if re.search(r"[A-Z]{3}", s) else s
    return re.sub(r"[\s.,,。・·\-'’\"&*]", "", s)


def is_corp(name: str) -> bool:
    return bool(CORP.search(nfkc(name))) or len(re.sub(r"\s", "", name)) > 6


def is_fund(name: str) -> bool:
    return bool(FUND.search(nfkc(name)))


def num(s: Any) -> float | None:
    s = re.sub(r"[,%\s股]", "", nfkc(str(s or "")))
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------- pack

def write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def pick(r: dict, *names: str) -> str:
    for n in names:
        if r.get(n) not in (None, ""):
            return str(r[n]).strip()
    return ""


def pack_names(raw: Path, rows: list[dict]) -> dict[str, list[str]]:
    out = {r["c"]: [r["n"].rstrip("*"), "", r["m"], r.get("i") or ""] for r in rows}
    for f in ("L03", "O03", "R03"):
        for d in read_json(raw / "open" / f"{f}.json", []) or []:
            d = {k.strip(): v for k, v in d.items()}
            c = pick(d, "公司代號", "SecuritiesCompanyCode")
            if c in out:
                out[c][1] = tidy(pick(d, "公司名稱", "CompanyName"))
    return out


ROLE = [("董事長", "C"), ("副董事長", "D"), ("常務董事", "D"), ("董事", "D"), ("監察人", "S"), ("總經理", "G"), ("大股東", "B")]


def pack_insiders(raw: Path, valid: set[str], issued: dict[str, float]) -> dict:
    """{代號: [[姓名, 職務代碼, 持股%, 法人代表人], ...]}；只留董監、總經理與一成以上大股東，獨立董事與一般經理人不收。"""
    out: dict[str, dict[str, list]] = defaultdict(dict)
    month = ""
    for f in ("L11", "O11", "R11"):
        last: list | None = None
        for d in read_json(raw / "probe" / f"{f}.json", []) or []:
            d = {k.strip(): v for k, v in d.items()}
            c = pick(d, "公司代號", "SecuritiesCompanyCode")
            title, name = pick(d, "職稱"), tidy(pick(d, "姓名"))
            if c not in valid or not name:
                continue
            month = max(month, pick(d, "資料年月"))
            if "獨立" in title:
                last = None
                continue
            if "之法人代表人" in title:
                if last is not None and last[4] == c and name not in last[3]:
                    last[3].append(name)
                    if title.startswith("董事長"):
                        last[5] = name
                continue
            role = next((v for k, v in (("副董事長", "D"), *ROLE) if title.startswith(k)), None)
            if not role:
                last = None
                continue
            sh = num(pick(d, "目前持股")) or 0
            pct = round(sh / issued[c] * 100, 2) if issued.get(c) else None
            cur = out[c].setdefault(name, [name, "", pct, [], c, ""])
            if role not in cur[1]:
                cur[1] += role
            last = cur if role in "CDS" else None
    y = f"{int(month[:-2]) + 1911}-{month[-2:]}" if month else ""
    return {"asOf": y, "stocks": {c: [[v[0], v[1], v[2], v[3], v[5]] for v in m.values()] for c, m in sorted(out.items())}}


def investee_rows(d: dict) -> list[list]:
    """財報兩張表合併成 [投資方, 被投資公司, 持股%]；同一對只留一次。列在「合併子公司」表的多一個 1，代表有控制力。"""
    rows, seen = [], {}
    for src in ("inv", "sub"):
        for a, b, pct in d.get(src) or []:
            a, b = tidy(a), tidy(b)
            if not b or pct is None or pct <= 0 or pct > 100:
                continue
            k = (key(a), key(b))
            if k not in seen:
                seen[k] = [a, b, pct]
                rows.append(seen[k])
            if src == "sub" and len(seen[k]) == 3:
                seen[k].append(1)
    return rows


def pack_investees(raw: Path) -> dict:
    out = {}
    for p in sorted((raw / "ix").glob("*.json")):
        d = read_json(p, {}) or {}
        if d.get("none") or d.get("error"):
            continue
        out[p.stem] = {"period": d["period"], "rows": investee_rows(d)}
    return out


PCT = re.compile(r"^\d{1,3}(?:\.\d+)?%?$")
ROC_DATE = re.compile(r"(1[01]\d)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def holder_rows(rec: dict, issued: float | None) -> tuple[list[list], str]:
    """從年報表格儲存格讀出 [姓名, 持股%]。同一張表「股數÷比例」應該都等於總股數，差太多的列代表讀錯欄，不收。"""
    got: list[list] = []
    date = ""
    for pg in rec.get("d") or []:
        for tb in pg["t"]:
            head = "".join("".join(r) for r in tb[:10])
            if rec["kind"] == "F04" and not (("本人" in head and "關係" in head) or ("持有股份" in head and "利用他人" in head)):
                continue
            if not date:
                m = ROC_DATE.search(pg.get("x") or "")
                if m:
                    date = f"{int(m[1]) + 1911}-{int(m[2]):02d}-{int(m[3]):02d}"
            for r in tb:
                i = next((k for k, c in enumerate(r) if c and re.search(r"[一-鿿A-Za-z]{2}", nfkc(c))), None)
                if i is None or i > 3:
                    continue
                name = nfkc(r[i])
                if re.search(r"姓名|持股比|股數|持有股份|前十大|關係人|名稱|備註|小計|合計$", name) and "公司" not in name:
                    continue
                if re.match(r"^(?:法定|法人|公司)?(?:代表人|負責人)", name):
                    continue
                sh = pct = None
                for c in (nfkc(c) for c in r[i + 1:i + 6] if c):
                    # 公司和它的代表人常擠在同一格（157,697,62619、4.220.00），只取前面那家公司的
                    two = re.match(r"\d{1,3}(?:,\d{3})+(?=\d)", c)
                    if sh is None and re.fullmatch(r"[\d,]{3,}", c):
                        sh = num(two[0] if two else c)
                    elif pct is None and PCT.match(c) and ("." in c or "%" in c or sh is not None):
                        pct = num(c)
                    elif pct is None and sh is not None and (two := re.match(r"\d{1,2}\.\d{2}(?=\d+\.\d)", c)):
                        pct = num(two[0])
                    if sh is not None and pct is not None:
                        break
                if not sh:
                    continue
                nm = tidy(name)
                if len(key(nm)) >= 2:           # 只剩「股份有限公司」的是跨行切斷的名稱，認不出是誰
                    got.append([nm, sh, pct])
    totals = sorted(sh / pct for _, sh, pct in got if pct and pct >= 0.5)
    base = totals[len(totals) // 2] * 100 if len(totals) >= 3 else issued
    out: list[list] = []
    seen: set[str] = set()
    for nm, sh, pct in got:
        if base:
            calc = sh / base * 100
            if pct is None:
                pct = round(calc, 2)
            elif abs(calc - pct) > max(0.25, pct * 0.2):
                continue
        if pct is None or not 0.05 <= pct <= 100 or key(nm) in seen:
            continue
        seen.add(key(nm))
        out.append([nm, round(pct, 2)])
    return out[:14], date


def pack_corp_owners(rec: dict) -> dict[str, list[list]]:
    """年報「法人股東之主要股東」：{法人股東: [[主要股東, %], ...]}。"""
    out: dict[str, list[list]] = {}
    for pg in rec.get("d") or []:
        for tb in pg["t"]:
            head = "".join("".join(r) for r in tb[:3])
            if "主要股東" not in head or "本人" in head or "獨立" in head:
                continue
            for r in tb:
                cells = [c for c in r if c]
                if len(cells) < 2 or "主要股東" in "".join(cells) or not is_corp(cells[0]):
                    continue
                owners = []
                for m in re.finditer(r"([^、,,;;()()%\d][^、;;%]*?)[((]?\s*(\d{1,3}(?:\.\d+)?)\s*[%%][))]?", nfkc("、".join(cells[1:]))):
                    nm = tidy(m[1].strip("()(): :、,-"))
                    if len(nm) >= 2:
                        owners.append([nm, float(m[2])])
                if owners:
                    out.setdefault(tidy(cells[0]), owners[:12])
    return out


def issued_shares() -> dict[str, float]:
    irb = read_json(sorted((DATA_DIR / "insider_irb110").glob("*.json"))[-1], {})["stocks"]
    return {c: v["issued"] for c, v in irb.items() if v.get("issued")}


def pack_open(raw: Path) -> dict:
    rows = read_json(DATA_DIR / "latest.json", [])
    ins = pack_insiders(raw, {r["c"] for r in rows}, issued_shares())
    write(REL_DIR / "names.json", pack_names(raw, rows))
    write(REL_DIR / "insiders.json", ins)
    return ins


def merge_holders(data: dict, code: str, rec: dict, issued: float | None) -> bool:
    """把一家的年報表格併進 holders.json 的結構；讀不到任何股東（多半是掃描檔）回傳 False。"""
    hr, date = holder_rows(rec, issued)
    if hr:
        data["stocks"][code] = {"date": date, "file": rec["file"], "rows": hr}
    for k, v in pack_corp_owners(rec).items():
        if key(k) and code:
            data["corpOwners"][k] = [code, v]
    return len(hr) >= 5


def pack(raw: Path) -> int:
    ins, inv, issued = pack_open(raw), pack_investees(raw), issued_shares()
    data: dict = {"stocks": {}, "corpOwners": {}, "tried": {}}
    stat: dict[str, int] = defaultdict(int)
    for p in sorted((raw / "top10").glob("*.json")):
        d = read_json(p, {}) or {}
        if d.get("d") or d.get("none"):
            data["tried"][p.stem] = 2026
        if not d.get("d"):
            stat["無檔案" if d.get("none") else "讀取失敗"] += 1
            continue
        stat["讀到" if merge_holders(data, p.stem, d, issued.get(p.stem)) else "掃描檔或讀不出"] += 1
    write(REL_DIR / "investees.json", inv)
    write(REL_DIR / "holders.json", data)
    log(f"整理完成：董監 {len(ins['stocks'])} 家（{ins['asOf']}）、財報轉投資 {len(inv)} 家、前十大股東 {dict(stat)}、法人的主要股東 {len(data['corpOwners'])} 筆")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "pack":
        sys.exit(pack(Path(sys.argv[2])))
    if len(sys.argv) > 1 and sys.argv[1] == "build":
        from relations_build import main
        sys.exit(main())
    sys.exit(__doc__)
