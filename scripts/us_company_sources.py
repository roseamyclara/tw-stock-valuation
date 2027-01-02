"""替 ETF 前十大持股找公司簡介的出處：只讀 SEC 申報文件（10-K、20-F、40-F、10-Q、8-K／6-K 新聞稿）。

這支只抓原文片段和關鍵字次數，不寫簡介；中文簡介存在 scripts/us_company_profiles.json，
每一則都帶出處與日期。生技公司的療法、疾病分類用年報裡的關鍵字次數判斷。

用法：python us_company_sources.py 代號清單.json 輸出目錄 [分片 i/n]
"""
from __future__ import annotations

import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from us_etf_raw import SEC, dump, get, polite

ANNUAL = ("10-K", "20-F", "40-F", "10-K405", "10-KT")
VERB = r"(?:launch|begin|start|expand|build|open|construct|introduce|commerciali[sz]e|initiate|submit|file (?:a|an|our)|complete|close|ramp|double|triple|invest|deploy|deliver|enter|bring|increase (?:our )?capacity|break ground|commence|acquire|spin|separate|develop|roll out|ship|report (?:topline|data))"
PLAN = re.compile(rf"\b(?:we|company|it|management|partnership|trust)?\s*(?:also |currently |now )?(?:plans?|intends?|expects?|aims?|targets?|anticipates?) (?:to |that .{{0,60}}? will )(?:\w+ly )?{VERB}|"
                  rf"(?:is|are|remains?|be) (?:expected|planned|scheduled|slated|on track|targeted|anticipated) to (?:be (?:completed|operational|commissioned|available|launched|built|in service|online|ready)|come online|go live|enter service|{VERB})|on track to {VERB}|\bwill (?:\w+ly )?{VERB}|\bannounced (?:plans|an agreement|a (?:definitive|strategic|new|multi)|the (?:launch|acquisition|expansion))|"
                  r"definitive agreement|under construction|\bby (?:the end of |late |mid-?|early |year-end )?20(?:2[6-9]|3\d)\b|first half of 20|second half of 20", re.I)
NEWFIELD = re.compile(r"\b(?:expan\w+ (?:our \w+ )?(?:into|beyond)|enter(?:ed|ing|s)? (?:the \w+ ?\w* (?:market|business|space)|new|into the)|entry into|diversif\w+ (?:into|our|beyond)|new (?:market|business|segment|vertical|categor|end market|platform|product|growth)|adjacent|first[- ]ever|"
                      r"(?:recently|newly) (?:launched|acquired)|launched|unveiled|introduced|pivot|transition(?:ed|ing)? (?:to|into|from)|convert\w* .{0,40}(?:data center|AI)|robot\w*|quantum|humanoid|stablecoin|tokeniz\w*|agentic|data centers?)\b", re.I)
ABOUT = re.compile(r"^(?:[“\"]?[A-Z][\w.,&’'“”\"()\- ]{1,140}?|We|Our company|The Company)(?:,[^,]{3,120},)? (?:is|are) (?:a|an|the|one|engaged|primarily|among|focused|dedicated|committed to developing)\b|"
                   r"^(?:We|The Company|Our \w+ segment|[A-Z][\w&’'. ]{1,40}) (?:\w+ly )?(?:design|develop|manufactur|provide|operate|offer|own|sell|produce|deliver|market|explore|mine|acquire|invest|generate|distribute)\w*\b")
ACCT = re.compile(r"fair value|amortiz|\bASC\b|\bASU\b|impairment|lease (?:liabilit|payment)|income tax|deferred tax|dividend|repurchase|notes? due|credit (?:facility|agreement)|purchase price|audit|GAAP|goodwill|stock-based|compensation|internal control|indenture|interest rate|covenant|"
                  r"not necessarily indicative|interim|lawsuit|expected (?:life|term)|volatilit|hedg|derivativ|proved (?:developed|undeveloped)|undeveloped reserves|non-cash|lease terms?|transition report|greenhouse|scope [12]|record date|performance obligation|remaining backlog|stock option|maturit|litigation|plaintiff|court|could (?:adversely|materially|harm)|may not|no assurance|cannot (?:predict|assure)|annual meeting|proxy|shareholder vote|backlog .{0,40}recogni", re.I)
BOILER = re.compile(r"forward-looking|safe harbor|incorporated by reference|table of contents|webcast|conference call|non-GAAP|check mark|annual report on form", re.I)

# 生技療法與疾病：關鍵字（年報全文次數）
TOPICS = {
    "抗體藥物複合體（ADC）": r"antibody[- ]drug conjugate|\bADCs?\b",
    "雙特異性與多特異性抗體": r"bispecific|trispecific|multispecific|T[- ]cell engager",
    "mRNA": r"\bmRNA\b|messenger RNA",
    "RNA 干擾與反義寡核苷酸": r"\bsiRNA\b|RNAi\b|RNA interference|antisense|oligonucleotide",
    "基因編輯（CRISPR）": r"CRISPR|gene[- ]editing|base editing|prime editing",
    "基因治療": r"gene therap|\bAAV\b",
    "細胞治療（CAR-T）": r"CAR[- ]T|chimeric antigen receptor|cell therap",
    "放射性藥物": r"radiopharmaceutical|radioligand|radionuclide|lutetium|actinium",
    "蛋白質降解": r"protein degrad|PROTAC|molecular glue|\bdegraders?\b",
    "癌症免疫療法": r"immuno-?oncology|checkpoint inhibitor|PD-1|PD-L1",
    "疫苗": r"vaccin",
    "AI 新藥開發": r"(artificial intelligence|machine learning).{0,80}(drug|discover|therapeutic)",
    "阿茲海默症": r"Alzheimer",
    "帕金森氏症與運動疾病": r"Parkinson|Huntington|essential tremor",
    "精神疾病與憂鬱症": r"depressi(?:on|ve)|schizophreni|bipolar|psychiatr",
    "癲癇": r"epileps|seizure",
    "罕見疾病": r"rare disease|orphan drug|ultra-rare",
    "減重與肥胖": r"obesity|weight (?:loss|management)|GLP-1",
    "糖尿病": r"diabet",
    "脂肪肝炎（MASH）": r"\bMASH\b|\bNASH\b|steatohepatitis",
    "心血管疾病": r"cardiovascular|heart failure|cardiomyopathy|hypertension|lipoprotein",
    "自體免疫與發炎": r"autoimmune|lupus|psoriasis|rheumatoid|ulcerative colitis|Crohn|atopic dermatitis|myasthenia",
    "眼科": r"ophthalm|macular degeneration|retina|glaucoma|dry eye",
    "腎臟病": r"kidney|nephropath|renal disease",
    "血液疾病": r"hemophilia|sickle cell|thalassemia|myelofibrosis|hematolog",
    "感染與抗病毒": r"antiviral|\bHIV\b|hepatitis B|influenza|antibiotic|RSV\b",
    "神經肌肉疾病": r"muscular dystroph|Duchenne|spinal muscular|\bALS\b|amyotrophic",
    "呼吸道疾病": r"\bCOPD\b|asthma|cystic fibrosis|pulmonary (?:fibrosis|arterial)",
    "疼痛": r"\bpain\b|analges|migraine",
    "女性健康": r"endometriosis|menopaus|contracepti|women.s health",
    "聽力與耳科": r"hearing loss|otolog",
    "皮膚科與醫美": r"dermatolog|aesthetic|botulinum",
}
# 其他新興題材，同樣用年報關鍵字判斷
TOPICS_TECH = {
    "小型模組化反應爐（SMR）": r"small modular (?:nuclear )?reactor|\bSMRs?\b|advanced reactor|microreactor",
    "核融合": r"nuclear fusion|fusion energy",
    "電動垂直起降飛行器（eVTOL）": r"\beVTOL\b|air taxi|advanced air mobility",
    "低軌衛星通訊": r"low[- ]earth[- ]orbit|\bLEO\b|satellite constellation|direct[- ]to[- ](?:device|cell)",
    "火箭發射": r"launch vehicle|orbital launch|rocket launch",
    "液冷與散熱": r"liquid cool|direct[- ]to[- ]chip|immersion cooling|thermal management",
    "共同封裝光學與矽光子": r"co-?packaged optic|silicon photonics|optical transceiver|optical interconnect",
    "高頻寬記憶體（HBM）": r"high[- ]bandwidth memory|\bHBM\d?\b",
    "先進封裝": r"advanced packaging|chiplet|CoWoS|hybrid bonding",
    "碳化矽與氮化鎵": r"silicon carbide|gallium nitride|\bSiC\b|\bGaN\b",
    "客製化 AI 晶片（ASIC）": r"custom (?:silicon|AI|accelerator|ASIC)|\bASICs?\b|\bXPUs?\b",
    "穩定幣": r"stablecoin",
    "比特幣挖礦": r"bitcoin min(?:ing|er)|hash ?rate",
    "企業持有比特幣": r"bitcoin treasury|bitcoin holdings|our bitcoin",
    "預測市場": r"prediction market|event contract",
    "自駕計程車": r"robotaxi|autonomous ride|driverless",
    "光達": r"\bLiDAR\b",
    "AI 代理人": r"AI agents?|agentic",
    "邊緣運算": r"edge computing|edge AI",
    "數位孿生": r"digital twin",
    "燃料電池": r"fuel cell",
    "地熱": r"geothermal",
    "大型儲能系統": r"energy storage system|battery energy storage|grid[- ]scale storage",
    "資料中心用電": r"data center (?:load|demand|customers)|hyperscale",
    "液化天然氣（LNG）": r"liquefied natural gas|\bLNG\b",
    "碳捕捉": r"carbon capture",
    "稀土磁鐵": r"rare earth|neodymium|permanent magnet",
    "反無人機": r"counter[- ](?:UAS|drone|unmanned)",
    "無人機與無人載具": r"unmanned (?:aerial|aircraft|systems)|\bUAS\b|\bUAV\b|drones?\b",
    "高超音速武器": r"hypersonic",
    "擴增與虛擬實境": r"augmented reality|virtual reality|mixed reality|smart glasses",
    "先買後付": r"buy now,? pay later|\bBNPL\b",
    "網路安全零信任": r"zero trust",
    "太空國防": r"space-based|national security space|missile (?:warning|defense)",
}
_CASED = r"\b(ADC|MASH|ALS|AAV|HIV|RSV|SMR|LEO|HBM|SiC|ASIC|LNG|UAS|BNPL)"
TOPIC_RX = {k: re.compile(v if re.search(_CASED, v.replace(r"\b", "")) is None else v, 0 if re.search(r"\\b\(?(?:ADC|MASH|SMR|LEO|HBM|SiC|ASIC|LNG)|ALS\\b|AAV|RSV", v) else re.I)
            for k, v in {**TOPICS, **TOPICS_TECH}.items()}
# 區分大小寫的規則裡，一般單字的句首大寫另外補上
TOPIC_RX = {k: (re.compile(re.sub(r"(?<![\\\w])([a-z])(?=[a-z]{3})", lambda m: f"[{m[1].upper()}{m[1]}]", rx.pattern)) if not rx.flags & re.I else rx)
            for k, rx in TOPIC_RX.items()}


def text_of(doc: str) -> str:
    doc = re.sub(r"(?is)<(script|style|ix:header)[^>]*>.*?</\1>", " ", doc)
    doc = re.sub(r"(?i)</?(p|div|br|tr|li|h\d)[^>]*>", "\n", doc)
    doc = html.unescape(re.sub(r"<[^>]+>", " ", doc))
    doc = re.sub(r"[ \t\xa0\u200b]+", " ", doc)
    return re.sub(r"\s*\n\s*", "\n", doc)


def business(t: str) -> str:
    """年報的業務章節：取最後一個像標題的 Item 1 Business（前面的是目錄）。"""
    best = ""
    for m in re.finditer(r"(?i)\bitem\s*(?:1\.?|4\.?)\s*[\n:—–.\- ]*\s*(?:description of )?(business|information on the company)\b", t):
        end = re.search(r"(?i)\n\s*item\s*(?:1a|1b|2|4a|5)\.?\s", t[m.end() + 200:])
        seg = t[m.end(): m.end() + 200 + (end.start() if end else 120000)]
        if len(seg) > len(best):
            best = seg
    if len(best) < 2500:
        m = re.search(r"(?i)\n(overview|business overview|our company|company overview|general)\n", t)
        best = t[m.end(): m.end() + 60000] if m else t[:60000]
    return best


def sentences(t: str) -> list[str]:
    t = re.sub(r"\s+", " ", t)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"])", t) if 50 < len(s) < 420]


def pick(ss: list[str], rx: re.Pattern, n: int, limit: int) -> list[str]:
    """挑最像計畫或新領域的句子：有年份、公布、開始這類字的加分，會計與風險用語不要。"""
    got, seen = [], set()
    for i, s in enumerate(ss):
        m = rx.findall(s)
        if not m or BOILER.search(s) or ACCT.search(s) or s[:50] in seen:
            continue
        seen.add(s[:50])
        got.append((min(len(m), 3) + 2 * bool(re.search(r"20(?:2[6-9]|3\d)", s)) + bool(re.search(r"announce|launch|begin|expand|first|new", s, re.I)) - i / 2000, i, s))
    best, size, out = sorted(got, reverse=True)[:n], 0, []
    for _, i, s in sorted(best, key=lambda x: x[1]):
        if size + len(s) <= limit or not out:
            out.append(s)
            size += len(s)
    return out


def about(ss: list[str], limit: int = 900) -> str:
    """說明公司做什麼的前幾句。"""
    out, size = [], 0
    for s in ss:
        if ABOUT.search(s) and not BOILER.search(s) and not ACCT.search(s) and not re.search(r"(?i)incorporated (?:in|under)|emerging growth|exempted company|headquarter|telephone|filer", s):
            out.append(s)
            size += len(s)
            if size > limit:
                break
    return " ".join(out)


def fetch(cik: int, name: str) -> dict:
    raw = polite(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if not raw:
        return {"err": "submissions"}
    j = json.loads(raw)
    r = j["filings"]["recent"]
    rows = list(zip(r["form"], r["filingDate"], r["accessionNumber"], r["primaryDocument"], r["reportDate"], r.get("items", [""] * len(r["form"]))))
    out = {"name": j.get("name"), "sic": j.get("sicDescription"), "cik": cik}

    def url(acc: str, doc: str) -> str:
        return f"{SEC}/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"

    ann = next((x for x in rows if x[0] in ANNUAL), None)
    if ann:
        u = url(ann[2], ann[3])
        t = text_of(polite(u) or "")
        b = sentences(business(t))
        whole = sentences(t[:400000])
        a = about(b)
        if len(a) < 250:
            a = about(whole)
        out["annual"] = {"form": ann[0], "filed": ann[1], "period": ann[4], "url": u, "len": len(t), "about": a[:1300],
                         "open": re.sub(r"\s+", " ", business(t)[:900]), "plan": pick(b + whole, PLAN, 7, 1500), "new": pick(b + whole, NEWFIELD, 5, 1000)}
        kw = {k: len(rx.findall(t)) for k, rx in TOPIC_RX.items()}
        out["kw"] = {k: v for k, v in kw.items() if v >= 3}
    q = next((x for x in rows if x[0] == "10-Q"), None)
    if q and (not ann or q[1] > ann[1]):
        u = url(q[2], q[3])
        t = text_of(polite(u) or "")
        ss = sentences(t)
        out["q"] = {"filed": q[1], "url": u, "plan": pick(ss, PLAN, 6, 1200), "new": pick(ss, NEWFIELD, 3, 600)}
    k = next((x for x in rows if (x[0] == "8-K" and "2.02" in (x[5] or "")) or x[0] == "6-K"), None)
    if k:
        idx = polite(f"{SEC}/Archives/edgar/data/{cik}/{k[2].replace('-', '')}/index.json")
        try:
            names = [i["name"] for i in json.loads(idx)["directory"]["item"]]
        except Exception:  # noqa: BLE001
            names = []
        ex = next((n for n in names if re.search(r"(?i)(ex[-_]?99|991|exhibit99|press|release|er\d|earn)", n) and n.lower().endswith((".htm", ".html"))), None)
        if ex or k[0] == "6-K":
            u = url(k[2], ex or k[3])
            t = text_of(polite(u) or "")
            ss = sentences(t)
            out["pr"] = {"form": k[0], "filed": k[1], "url": u, "head": " ".join(x for x in ss[:5] if not BOILER.search(x))[:600],
                         "plan": pick(ss, PLAN, 6, 1200), "new": pick(ss, NEWFIELD, 3, 600)}
    return out


def main() -> None:
    src, out = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
    i, n = (int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "0/1").split("/"))
    cik = {v["ticker"]: int(v["cik_str"]) for v in get("/files/company_tickers.json").json().values()}
    todo = [t for t in src if t.replace("/", "-").replace(".", "-") in cik][i::n]
    print("清單", len(src), "SEC 有", len(todo), flush=True)
    res = {}

    def one(t: str):
        try:
            return t, fetch(cik[t.replace("/", "-").replace(".", "-")], t)
        except Exception as exc:  # noqa: BLE001
            return t, {"err": str(exc)[:200]}

    with ThreadPoolExecutor(6) as ex:
        for k, (t, got) in enumerate(ex.map(one, todo)):
            res[t] = got
            if k % 100 == 0:
                print(k, flush=True)
    dump(out / f"co_{i}.json.gz", res)


if __name__ == "__main__":
    main()
