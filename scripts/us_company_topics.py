"""把年報裡的題材詞次數轉成「公司 → 題材」對照表 us_company_topics.json。

用法：python us_company_topics.py co_0.json.gz
規則：生技題材只看醫藥類公司（SEC 行業別），年報提到 12 次以上；新興題材 15 次以上。
DROP 是看過後確認誤判的（例：保險公司年報的 ADC 是責任險準備金），ADD 是年報用藥名不用療法名、
次數因此偏低的大公司。改了 TOPICS 或重讀年報後重跑一次。
"""
import gzip
import json
import re
import sys
from pathlib import Path

from us_company_sources import TOPICS

BIO_SIC = re.compile(r"Pharma|Biolog|Medicinal|Diagnostic|Surgical|Medical|Dental|Health|Laborator|X-Ray|Electromedical|Ophthalmic|Orthopedic|Biological", re.I)
BIO_MIN, TECH_MIN = 12, 15
DROP = {
    "客製化 AI 晶片（ASIC）": {"HUT", "HIVE", "ASTS", "FTNT", "HODL", "ACGL", "CORZ", "SEDG", "STM", "IFNNY"},
    "燃料電池": {"AEP", "SO", "GTX"}, "大型儲能系統": {"SO", "SOMN"}, "無人機與無人載具": {"DJT"},
    "低軌衛星通訊": {"GILD", "ZYME"}, "先進封裝": {"AIP", "ARM"}, "穩定幣": {"OPRA"},
    "資料中心用電": {"P", "DT", "ETR", "NOK"}, "碳捕捉": {"RYN", "MTZ"}, "小型模組化反應爐（SMR）": {"AFL"},
    "液化天然氣（LNG）": {"WEC", "CVX", "COP", "BP", "PBR", "E", "NGG"}, "AI 代理人": {"G", "BABA", "V"},
    "癲癇": {"CBLL"}, "精神疾病與憂鬱症": {"TEM"}, "腎臟病": {"UTHR"}, "RNA 干擾與反義寡核苷酸": {"CRSP", "AGIO"},
}
ADD = {
    "抗體藥物複合體（ADC）": ["PFE", "ABBV", "RHHBY", "DSNKY", "JP3475350009", "JNJ", "GILD", "ADCT"],
    "雙特異性與多特異性抗體": ["AMGN", "RHHBY", "ABBV", "JNJ", "REGN", "KYG0146B1032"],
    "阿茲海默症": ["LLY", "ESALY", "JP3160400002", "RHHBY"], "減重與肥胖": ["LLY", "NVO", "AMGN", "PFE"],
    "低軌衛星通訊": ["SPCX", "IRDM", "VSAT", "RKLB"], "共同封裝光學與矽光子": ["COHR", "LITE", "AVGO", "AAOI", "MRVL"],
    "高頻寬記憶體（HBM）": ["KR7000660001", "KR7005930003", "MU"], "客製化 AI 晶片（ASIC）": ["AVGO", "MRVL", "TW0003443008", "TW0003661007"],
    "液冷與散熱": ["VRT", "MOD", "NVT"], "火箭發射": ["RKLB", "FLY", "SPCX"], "小型模組化反應爐（SMR）": ["SMR", "OKLO", "BWXT"],
    "太空國防": ["SPCX", "RKLB", "LHX", "VOYG"], "預測市場": ["HOOD"], "碳化矽與氮化鎵": ["WOLF"], "AI 新藥開發": ["RXRX", "SDGR", "ABSI", "LTRN", "ABCL"],
}


def build(src: dict) -> dict:
    out: dict[str, list[str]] = {}
    for cid, v in src.items():
        bio = bool(BIO_SIC.search(v.get("sic") or ""))
        ts = []
        for t, n in (v.get("kw") or {}).items():
            if cid in DROP.get(t, ()):
                continue
            if t in ("無人機與無人載具", "稀土磁鐵"):      # 已經有專屬的「無人機」「稀土與戰略金屬」分類
                continue
            if t in TOPICS and bio and n >= BIO_MIN or t not in TOPICS and not bio and n >= TECH_MIN:
                ts.append((-n, t))
        if ts:
            out[cid] = [t for _, t in sorted(ts)]
    for t, ids in ADD.items():
        for cid in ids:
            if t not in out.setdefault(cid, []):
                out[cid].append(t)
    return dict(sorted(out.items()))


if __name__ == "__main__":
    res = build(json.load(gzip.open(sys.argv[1])))
    (Path(__file__).parent / "us_company_topics.json").write_text(json.dumps(res, ensure_ascii=False, indent=0) + "\n")
    print(len(res), "家")
