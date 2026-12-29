"""把 raw/pdf 讀到的附註套進網站資料（用正式程式的同一套函式）。用法：apply.py <repo>"""
import collections, glob, json, os, sys
REPO = sys.argv[1]; HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO + "/scripts")
import build_note_disclosures as B
from build_operating_leads import load_docs, save_docs, build_latest, read_json, write_json, DATA_DIR, LATEST_OUT, drop_partial_total
from contract_notes import read_contract, tidy, unit_factor, unit_mismatch
meta = {str(r["c"]): r for r in read_json(DATA_DIR / "latest.json", []) if len(str(r.get("c") or "")) == 4 and str(r["c"]).isdigit()}
docs = load_docs(sorted(meta)); C = collections.Counter(); log = []
FIN = [r["c"] for r in meta.values() if any(h in str(r.get("i")) for h in ("金融", "保險"))]
# 1. 清掉舊程式從附註抓來、已知有問題的合約負債（鴻海單位、金控保險合約負債、只涵蓋一部分的總額）
for c, d in docs.items():
    for p, r in (d.get("periods") or {}).items():
        drop_partial_total(r)
        if c != "2330" and any(r.get(k + "Source") == "notes" for k in B.CONTRACT_FIELDS):
            for k in B.CONTRACT_FIELDS:
                if r.get(k + "Source") == "notes":
                    log.append(("清除", c, p, k, r[k])); r[k] = r[k + "Source"] = None
                    r.setdefault("status", {})[k] = "not_separately_disclosed"
                r[k + "Note"] = None
            r["data_source"] = "balance_sheet" if any(r.get(k) is not None for k in B.CONTRACT_FIELDS) else None
        if c != "2330":
            for k in B.CONTRACT_FIELDS:
                if r.get(k) is None: r.pop(k + "Note", None)
# 2. 官方整包 iXBRL 主表有「合約負債」、網站（E 點通）沒有的：多半是剛公開發行的興櫃公司
NAMES = {"CurrentContractLiabilities": "contractCurrent", "NoncurrentContractLiabilities": "contractNoncurrent"}
for f in sorted(glob.glob(HERE + "/raw/ix-*.json")):
    p = f[-11:-5]
    for c, v in json.load(open(f)).items():
        r = (docs.get(c, {}).get("periods") or {}).get(p)
        if not v or r is None or r.get("contractCurrent") is not None: continue
        got = {}
        for x in v["facts"]:
            k = NAMES.get(x[0].split(":")[-1])
            if k and x[1] == B.quarter_end(p) and not x[2] and any(ch.isdigit() for ch in x[3]):
                got[k] = int(x[3].replace(",", "")) * 10 ** int(x[4] or 0)
        if "contractCurrent" not in got: continue
        for k, n in got.items():
            r[k] = n; r[k + "Source"] = "balance_sheet"; r.setdefault("status", {})[k] = "reported"
        r["data_source"] = "balance_sheet"; r["balanceSheetBasis"] = "financial_statement"
        if len(got) == 2: r["contractTotal"] = sum(got.values()); r["contractTotalSource"] = "balance_sheet"; r["status"]["contractTotal"] = "calculated"
        C["主表補上"] += 1; log.append(("主表補", c, p, "contractCurrent", n))
over = json.load(open(HERE + "/tools/manual.json")) if os.path.exists(HERE + "/tools/manual.json") else {}
files = sorted(glob.glob(HERE + "/raw/pdf/*/*.json"), key=lambda f: f.split("/")[-2], reverse=True)   # 新的期別先
for f in files:
    c, p = os.path.basename(f)[:-5], f.split("/")[-2]; d = json.load(open(f))
    if c not in docs or p not in (docs[c].get("periods") or {}) and "d" not in d: continue
    row = docs[c].setdefault("periods", {}).setdefault(p, {})
    if "d" not in d:
        C["沒有檔案" if d.get("none") else "抓取失敗"] += 1; continue
    v = B.empty_note_values(); key = f"{c}-{p}"
    if d["chars"] < 3000 and key not in over: v.why = "unreadable"
    else:
        pages = [tidy(x) for _, x in d["d"]]
        con = [x for x in pages if B.is_contract_text(x)]
        r = read_contract(con, unit_factor([u for _, u in d["units"]] + pages)) if con else {"dates": {}, "none": False}
        if unit_mismatch(pages) and key not in over: print("單位不同，要人工看", key); r = {"dates": {}, "none": False}; over[key] = {"why": "unreadable"}
        if key in over: r["dates"] = dict(over[key].get("dates", {})); r["none"] = over[key].get("none", r["none"])
        v.update(B.contract_row(r["dates"].get(B.quarter_end(p))))
        v.history = {f"{k[:4]}Q{int(k[5:7]) // 3}": B.contract_row(x) for k, x in r["dates"].items() if k != B.quarter_end(p)}
        if all(v[k] is None for k in B.CONTRACT_FIELDS):
            v.why = over.get(key, {}).get("why") or B.blank_reason({"nil": [], **r}, pages, p)
    for k in ("notesPdfError", "notesIxbrlError", "notesError"): row.pop(k, None)
    row["notesPdfFilename"] = d["file"]
    B.apply_disclosures(row, v, "C", "mops_pdf_image" if key in over else "mops_pdf_notes", complete=True)
    also = B.apply_history(docs[c]["periods"], v, d["file"])
    C[v.why or "有金額"] += 1; C["一起補的期別"] += len(also)
if "--dry" not in sys.argv:
    save_docs(sorted(meta), meta, docs)
    write_json(LATEST_OUT, build_latest(meta, docs), compact=True)
print(C); print(collections.Counter((a, k) for a, c, p, k, _ in log)); print({a: sorted({c for b, c, *_ in log if a == b}) for a in ("清除", "主表補")})
S = build_latest(meta, docs)["stocks"]
print("仍空白（流動）", sum(1 for s in S.values() if s["contractCurrent"] is None), "三種都空白", sum(1 for s in S.values() if all(s.get(k) is None for k in B.CONTRACT_FIELDS)))
