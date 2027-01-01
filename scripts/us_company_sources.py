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
PLAN = re.compile(r"\b(we (?:plan|intend|expect to|aim|are (?:developing|building|expanding|investing|constructing|launching|entering)|will (?:launch|begin|expand|build|invest))|"
                  r"plans to|intends to|expects to (?:launch|begin|expand|complete|start|open)|expan(?:d|ding|sion) into|entered into (?:a|an) (?:definitive|agreement to acquire)|"
                  r"to acquire|acquisition of|new (?:facility|platform|product|market|business)|strategic (?:partnership|collaboration)|phase [123I]+ (?:trial|study)|topline|pipeline)\b", re.I)
NEWFIELD = re.compile(r"\b(expan\w+ into|enter(?:ed|ing)? (?:the|into the|new)|diversif\w+|new (?:market|business|segment|vertical|category|end market)|adjacent|transform\w*|acqui(?:red|re|sition)|launch\w*|first[- ]ever|beyond)\b", re.I)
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
TOPIC_RX = {k: re.compile(v, re.I if not re.search(r"\\b(ADC|MASH|ALS|AAV|HIV|RSV)", v) else 0) for k, v in TOPICS.items()}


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
    out, size, seen = [], 0, set()
    for s in ss:
        if rx.search(s) and not BOILER.search(s) and s[:60] not in seen:
            seen.add(s[:60])
            out.append(s)
            size += len(s)
            if len(out) >= n or size > limit:
                break
    return out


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
        b = business(t)
        ss = sentences(b)
        out["annual"] = {"form": ann[0], "filed": ann[1], "period": ann[4], "url": u, "len": len(t),
                         "about": " ".join(x for x in ss if not BOILER.search(x))[:1100],
                         "plan": pick(ss[6:], PLAN, 5, 900), "new": pick(ss[6:], NEWFIELD, 4, 700)}
        kw = {k: len(rx.findall(t)) for k, rx in TOPIC_RX.items()}
        out["kw"] = {k: v for k, v in kw.items() if v >= 3}
    q = next((x for x in rows if x[0] == "10-Q"), None)
    if q and (not ann or q[1] > ann[1]):
        u = url(q[2], q[3])
        t = text_of(polite(u) or "")
        i = [m.end() for m in re.finditer(r"(?i)management.s discussion and analysis", t)]
        seg = t[i[1]: i[1] + 60000] if len(i) > 1 else t[20000:80000]
        ss = sentences(seg)
        out["q"] = {"filed": q[1], "url": u, "plan": pick(ss, PLAN, 4, 800), "new": pick(ss, NEWFIELD, 2, 400)}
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
            out["pr"] = {"form": k[0], "filed": k[1], "url": u, "head": " ".join(x for x in ss[:4] if not BOILER.search(x))[:500],
                         "plan": pick(ss[3:], PLAN, 3, 600)}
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
