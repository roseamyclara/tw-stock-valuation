"""暫時：探測可用的持股、董監、年報來源（不合併到 main）。"""
import json, re, sys, time, pathlib, requests
OUT = pathlib.Path(__file__).resolve().parent.parent / "relations_raw" / "probe"
OUT.mkdir(parents=True, exist_ok=True)
S = requests.Session()
S.headers.update({"User-Agent": "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
def get(url, name, method="GET", **kw):
    for a in range(3):
        try:
            r = S.request(method, url, timeout=60, **kw)
            print(name, r.status_code, len(r.content), r.headers.get("content-type"), flush=True)
            time.sleep(4 if "openapi.twse" in url else 2)
            return r
        except Exception as e:
            print(name, "ERR", str(e)[:200], flush=True); time.sleep(5)
def save(name, b):
    (OUT / name).write_bytes(b)
r = get("https://openapi.twse.com.tw/v1/swagger.json", "twse-swagger")
if r is not None and r.ok:
    d = r.json(); save("twse_paths.txt", "\n".join(f"{p}\t{list(v.values())[0].get('summary','')}" for p, v in d["paths"].items()).encode())
r = get("https://www.tpex.org.tw/openapi/swagger.json", "tpex-swagger")
if r is not None and r.ok:
    d = r.json(); save("tpex_paths.txt", "\n".join(f"{p}\t{list(v.values())[0].get('summary','')}" for p, v in d["paths"].items()).encode())
for name, url in {
  "L02": "https://openapi.twse.com.tw/v1/opendata/t187ap02_L", "L11": "https://openapi.twse.com.tw/v1/opendata/t187ap11_L",
  "O02": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap02_O", "O11": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap11_O",
  "R02": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap02_R", "R11": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap11_R",
}.items():
    r = get(url, name)
    if r is not None and r.ok: save(name + ".json", r.content)
for code, per in (("4174", "2026Q3"), ("6945", "2026Q3"), ("6696", "2026Q2"), ("7832", "2026Q2"), ("7876", "2026Q2"), ("9945", "2026Q3"), ("7850", "2026Q2")):
    y, q = per.split("Q")
    for rid in "CA":
        r = get("https://mopsov.twse.com.tw/server-java/t164sb01", f"ix-{code}-{rid}", params={"step": 1, "CO_ID": code, "SYEAR": y, "SSEASON": q, "REPORT_ID": rid})
        if r is not None and len(r.content) > 50000:
            save(f"ix_{code}_{per}_{rid}.html", r.content); break
for code in ("7832", "6696", "7850", "4174"):
    for mtype, year in (("F", "115"), ("F", "114"), ("B", "115")):
        r = get("https://doc.twse.com.tw/server-java/t57sb01", f"book-{code}-{mtype}-{year}", params={"step": 1, "colorchg": 1, "co_id": code, "year": year, "mtype": mtype})
        if r is not None: save(f"book_{code}_{mtype}_{year}.html", r.content)
