"""官方「財務報表整包下載」（iXBRL 季檔）：只留合約負債相關的科目與附註列。暫時工具，不合併到 main。"""
import collections, html, json, pathlib, re, sys, time, zipfile, requests
from concurrent.futures import ProcessPoolExecutor
ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
S = requests.Session()
S.headers.update({"User-Agent": "tw-stock-valuation/note-disclosures (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
LOG = []
def log(*a):
    LOG.append(" ".join(map(str, a))); print(LOG[-1], flush=True); (RAW / "log-bulk.txt").write_text("\n".join(LOG))
def get(y, q):
    p = f"/tmp/{y}Q{q}.zip"
    for a in range(4):
        time.sleep(5 + 60 * a); w = time.monotonic()
        try:
            with S.get("https://mopsov.twse.com.tw/server-java/FileDownLoad", params={"step": 9, "functionName": "show_file2", "fileName": f"tifrs-{y}Q{q}.zip", "filePath": f"/ifrs/{y}/"}, stream=True, timeout=180) as r:
                with open(p, "wb") as f:
                    for b in r.iter_content(1 << 20): f.write(b)
            if zipfile.is_zipfile(p):
                log(y, q, pathlib.Path(p).stat().st_size, f"{time.monotonic()-w:.0f}s"); return p
            log(y, q, "不是 zip", open(p, "rb").read(120))
        except requests.RequestException as e: log(y, q, str(e)[:120])
CTX = re.compile(r'<xbrli:context\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</xbrli:context>', re.S | re.I)
FACT = re.compile(r'<ix:nonfraction\b([^>]*?)(?:/>|>(.*?)</ix:nonfraction>)', re.S | re.I)
ATTR = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')
TXT = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()
WANT = re.compile(r"contractliab|contractasset|receiptsinadvance|advancereceipts|advancesfromcustomer|unearnedrevenue|temporaryreceipt|depositsreceived|othercurrentliabilities$|currentliabilities$|^liabilities$|refundliab", re.I)
def work(a):
    p, name, code, kind = a
    b = zipfile.ZipFile(p).read(name)
    try: t = b.decode("utf-8")
    except UnicodeDecodeError: t = b.decode("big5hkscs", "replace")
    if "<ix:non" not in t.lower() and "<ix:non" not in t: return code, None
    ctx = {}
    for i, body in CTX.findall(t):
        m = re.search(r"<xbrli:instant>\s*([\d-]+)", body, re.I)
        ctx[i] = (m[1] if m else None, bool(re.search(r"member\b", body, re.I)))
    facts = []; names = collections.Counter()
    for m in FACT.finditer(t):
        at = {k.lower(): v for k, v in ATTR.findall(m[1])}
        n = at.get("name", ""); loc = n.split(":")[-1]
        if not WANT.search(loc): continue
        inst, mem = ctx.get(at.get("contextref", ""), (None, None))
        facts.append([n, inst, int(bool(mem)), TXT(m[2]), at.get("scale", ""), at.get("sign", ""), at.get("unitref", ""), TXT(re.sub(r"^[^<]*>", "", t[max(0, m.start() - 700):m.start()]))[-90:]])
    rows = []
    for m in re.finditer(r"<tr\b.*?</tr>", t, re.S | re.I):
        x = m[0]
        if len(x) > 20000 or ("合約負債" not in x and "合約負債" not in html.unescape(x) and "ontract liab" not in x): continue
        s = TXT(x)
        if s and len(rows) < 30: rows.append(s[:260])
    unit = TXT(" ".join(re.findall(r"單位[^<]{0,30}", t)[:2]))
    return code, {"file": name.split("/")[-1], "kind": kind, "unit": unit, "facts": facts, "rows": rows, "n": t.count("合約負債"), "len": len(t)}
def main():
    codes = {r["c"] for r in json.loads((ROOT / "codes.json").read_text())}
    for per in [a for a in sys.argv[1:] if re.fullmatch(r"\d{4}Q\d", a)]:
        y, q = int(per[:4]), int(per[5]); out = RAW / f"ix-{per}.json"
        if out.exists(): continue
        p = get(y, q)
        if not p: continue
        best = {}
        for n in zipfile.ZipFile(p).namelist():
            m = re.search(r"-(cr|ir|er)\d*-(\d{4}\w*)-", n)
            if not m or m[2] not in codes: continue
            rank = {"cr": 0, "ir": 1, "er": 1}[m[1]]
            if m[2] not in best or rank < best[m[2]][0]: best[m[2]] = (rank, n, m[1])
        res = {}
        with ProcessPoolExecutor(4) as ex:
            for code, r in ex.map(work, [(p, n, c, k) for c, (_, n, k) in best.items()], chunksize=8): res[code] = r
        out.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
        log(per, "寫出", len(res), "缺", len(codes - set(res)))
        pathlib.Path(p).unlink()
if __name__ == "__main__": main()
