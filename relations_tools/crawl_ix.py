"""逐檔讀官方 iXBRL 財報，只留「合併子公司」「被投資公司」「關係人」三種表的公司名稱與持股比例。可接續。"""
import json, pathlib, re, sys, time, requests, html
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "relations_raw" / "ix"; OUT.mkdir(parents=True, exist_ok=True)
MIN = float(sys.argv[1]) if len(sys.argv) > 1 and __name__ == "__main__" else 30
S = requests.Session(); S.headers.update({"User-Agent": "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
FACT = re.compile(r'<ix:non(?:Numeric|Fraction) name="([^"]+)" contextRef="([^"]+)"[^>]*?(?:/>|>(.*?)</ix:non(?:Numeric|Fraction)>)', re.S)
def facts(b): return [(n.split(":")[-1], c, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", v))).strip()) for n, c, v in FACT.findall(b)]
def tup(doc, name): return [facts(m) for m in re.findall(r'<ix:tuple name="tifrs-notes:%s"[^>]*>(.*?)</ix:tuple>\s*</tr>' % name, doc, re.S)]
def num(s):
    try: return float(s.replace(",", ""))
    except ValueError: return None
def parse(doc, y, q):
    end = f"AsOf{y}" + {1: "0331", 2: "0630", 3: "0930", 4: "1231"}[q]
    sub, inv, rel = [], [], []
    def carry(v, prev): return prev if v in ('"', "〃", "''", "″", "”") else v
    p = ["", ""]
    for f in tup(doc, "TheConsolidatedEntities"):
        d = {}
        for n, c, v in f:
            if n.startswith("PercentageOfOwnership"):
                if c == end and "pct" not in d: d["pct"] = num(v)
            else: d.setdefault(n, v)
        a = carry(d.get("CompanyNameOfTheInvestor", ""), p[0]); p[0] = a
        sub.append([a, d.get("NameOfInvestee", ""), d.get("pct")])
    for f in tup(doc, "NamesLocationsAndRelatedInformationOfInvesteesOverWhichTheCompanyExercisesSignificantInfluence"):
        d = {}
        for n, c, v in f:
            d.setdefault("pct" if n.startswith("PercentageOfOwnership") else n, v)
        a = carry(d.get("CompanyNameOfTheInvestor", ""), p[1]); p[1] = a
        inv.append([a, d.get("CompanyNameOfTheInvestee", ""), num(d.get("pct", "") or "")])
    for name in ("NameAndRelatiohshipOfRelatedParty2", "NameAndRelatiohshipOfRelatedParty"):
        for f in tup(doc, name):
            d = {}
            for n, c, v in f: d.setdefault(re.sub(r"\d+$", "", n), v)
            if d.get("NameOfRelatedParty"): rel.append([d["NameOfRelatedParty"], d.get("RelatedPartyRelationship", "")])
    return {"asOf": end[4:], "sub": sub, "inv": inv, "rel": rel}
LOG = []; GAP = [4.0]
def fetch(code, y, q, rid):
    err = None
    for a in range(4):
        if a: time.sleep(45 * a)
        time.sleep(GAP[0]); w = time.monotonic()
        try:
            r = S.get("https://mopsov.twse.com.tw/server-java/t164sb01", params={"step": 1, "CO_ID": code, "SYEAR": y, "SSEASON": q, "REPORT_ID": rid}, timeout=30)
            LOG.append(f"{code} {rid} {y}Q{q} {r.status_code} {len(r.content)} {time.monotonic()-w:.1f}s")
            if r.status_code == 200:
                try: t = r.content.decode("utf-8")
                except UnicodeDecodeError: t = r.content.decode("big5hkscs", "replace")
                if "檔案不存在" in t or "查無" in t[:3000]: return None
                if "<ix:non" in t: return t
                err = "無 iXBRL " + re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", t))[:80]
            else: err = f"HTTP {r.status_code}"
        except requests.RequestException as e: GAP[0] = min(12, GAP[0] + 1); err = str(e)[:100]; LOG.append(f"{code} {rid} {err} {time.monotonic()-w:.1f}s")
    raise RuntimeError(err)
def main():
    rows = json.loads((ROOT / "docs/data/latest.json").read_text())
    rows.sort(key=lambda r: -(r.get("cap") or 0) * (0.05 if r["m"] == "esb" else 1))
    t0 = time.monotonic(); n = bad = 0
    for r in rows:
        code = r["c"]; p = OUT / f"{code}.json"
        if p.exists(): continue
        if time.monotonic() - t0 > MIN * 60: break
        res = None
        try:
            for y, q in (((2026, 2), (2025, 4)) if r["m"] == "esb" else ((2026, 3), (2026, 2))):
                for rid in "CA":
                    t = fetch(code, y, q, rid)
                    if t: res = {"period": f"{y}Q{q}", "report": rid, **parse(t, y, q)}; break
                if res: break
            p.write_text(json.dumps(res or {"none": True}, ensure_ascii=False, separators=(",", ":"))); n += 1; bad = 0
        except RuntimeError as e:
            bad += 1; print(code, e, flush=True)
            if bad >= 8: print("連續失敗，先停"); time.sleep(300); bad = 0
    (ROOT / 'relations_raw' / 'log-ix.txt').write_text('\n'.join(LOG) + f'\ngap {GAP[0]}')
    left = sum(1 for r in rows if not (OUT / f"{r['c']}.json").exists())
    print("ix 本輪", n, "剩", left, flush=True)
if __name__ == "__main__":
    if (ROOT / "relations_tools" / "use-bulk").exists(): print("改用官方整包檔 剩 0")
    else: main()
