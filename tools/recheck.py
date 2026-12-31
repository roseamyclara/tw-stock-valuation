"""把指定公司的財報附註重新套一次（用正式程式的同一套函式）。用法：recheck.py <repo> <代號:期別> …"""
import json, os, sys
REPO = sys.argv[1]; H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, REPO + "/scripts")
import build_note_disclosures as B
from build_operating_leads import load_docs, save_docs, build_latest, read_json, write_json, DATA_DIR, LATEST_OUT
from contract_notes import read_contract, tidy, unit_factor
from contract_review import review_docs
meta = {str(r["c"]): r for r in read_json(DATA_DIR / "latest.json", []) if len(str(r.get("c") or "")) == 4 and str(r["c"]).isdigit()}
docs = load_docs(sorted(meta)); over = json.load(open(H + "/tools/manual.json")); q = lambda k: f"{k[:4]}Q{int(k[5:7]) // 3}"
for x in sys.argv[2:]:
    c, p = x.split(":"); key = f"{c}-{p}"; d = json.load(open(f"{H}/raw/pdf/{p}/{c}.json")); row = docs[c]["periods"].setdefault(p, {})
    pages = [tidy(t) for _, t in d["d"]]; con = [t for t in pages if B.is_contract_text(t)]
    r = read_contract(con, unit_factor([u for _, u in d["units"]] + pages))
    if key in over: r["dates"], r["face"] = dict(over[key].get("dates", {})), {}
    v = B.empty_note_values(); v.update(B.contract_row(r["dates"].get(B.quarter_end(p))))
    v.history = {q(k): B.contract_row(y) for k, y in r["dates"].items() if k != B.quarter_end(p)}
    names = {"current": "contractCurrent", "noncurrent": "contractNoncurrent"}
    v.face = {q(k): [names[n] for n in ks] for k, ks in r["face"].items()}
    if all(v[k] is None for k in B.CONTRACT_FIELDS): v.why = over.get(key, {}).get("why") or B.blank_reason(r, pages, p)
    if row.get("notesPdfFilename") and row["notesPdfFilename"] != d["file"]: print("檔名不同", x, row["notesPdfFilename"], d["file"])
    row["notesPdfFilename"] = d["file"]
    B.apply_disclosures(row, v, "C", "mops_pdf_image" if key in over else "mops_pdf_notes", complete=True)
    B.note_face(row, v.face.get(p)); also = B.apply_history(docs[c]["periods"], v, d["file"])
    print(x, {k: row.get(k) for k in B.CONTRACT_FIELDS}, row.get("contractWhy"), row.get("contractOnFace"), "連同", also)
review_docs(docs)
if "--dry" not in sys.argv: save_docs(sorted(meta), meta, docs); write_json(LATEST_OUT, build_latest(meta, docs), compact=True)
