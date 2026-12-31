"""逐檔讀官方電子書的財報 PDF，只留提到合約負債的頁面文字。單線、每次請求間隔；被限流就停下來等並放慢，不換路徑。可接續。
用法：pdf.py <分鐘> <期別,期別(興櫃)>"""
import json, multiprocessing as mp, pathlib, queue, re, sys, time, requests
from urllib.parse import urljoin
ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"; MIN = float(sys.argv[1]); PER, ESB = sys.argv[2].split(",")
URL = "https://doc.twse.com.tw/server-java/t57sb01"
STATE = RAW / "pdf-state.json"
st = json.loads(STATE.read_text()) if STATE.exists() else {"gap": 5.0}
st["gap"] = max(5.0, st["gap"])
S = requests.Session()
S.headers.update({"User-Agent": "tw-stock-valuation/note-disclosures (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
LOGF = RAW / "log-pdf.txt"
_print = print
def print(*a, **k):
    _print(*a, **k); f = LOGF.open("a"); f.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n"); f.close()
class Throttled(RuntimeError): pass
last = [0.0]
def call(m, u, **k):
    err = None
    for a in range(4):
        if a: time.sleep(20 * a)
        d = st["gap"] - (time.monotonic() - last[0])
        if d > 0: time.sleep(d)
        last[0] = time.monotonic()
        try:
            r = S.request(m, u, timeout=120, **k)
            if r.status_code == 200: return r
            err = f"HTTP {r.status_code}"
            if r.status_code in (403, 429): raise Throttled(err)
        except requests.RequestException as e:
            err = str(e)[:140]
            if re.search("Forbidden|not allowed", str(e)): raise Throttled("Forbidden")   # 官方站拒絕：停下來並放慢
        print("  重試", a, u[-40:], err)
    raise RuntimeError(err)
TXT = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", s)).strip()
def listing(code, y):
    t = call("GET", URL, params={"step": "1", "colorchg": "1", "co_id": code, "year": y - 1911, "mtype": "A"}).content.decode("big5", "replace")
    if ".pdf" not in t and re.search("稍後|過量|頻繁", t): raise Throttled(TXT(t)[-80:])
    if ".pdf" not in t and "check2858" in t:
        t = call("GET", URL, params={"step": "1", "colorchg": "1", "co_id": code, "year": y - 1911, "mtype": "A", "check2858": "Y"}).content.decode("big5", "replace")
    out = []
    for row in re.split(r"(?i)<tr", t):
        f = re.search(r"(\w+\.pdf)", row)
        if f and f[1] not in [o[0] for o in out]: out.append([f[1], TXT("<" + row)[-170:]])
    return out
def pdf(code, fn):
    t = call("POST", URL, data={"step": "9", "kind": "A", "co_id": code, "filename": fn, "colorchg": "1", "DEBUG": "", "SKEY1": "", "SKEY2": "", "YEAR": "", "MDATE": "", "TYPE": ""}).content.decode("big5", "replace")
    m = re.search(r"""href=["'](/pdf/[^"']+\.pdf)["']""", t, re.I)
    if not m:
        if re.search("稍後|過量|頻繁", t): raise Throttled(TXT(t)[-80:])
        raise RuntimeError("沒有下載連結 " + TXT(t)[:100])
    b = call("GET", urljoin(URL, m[1])).content
    if not b.startswith(b"%PDF"): raise RuntimeError("不是 PDF")
    return b
def pick(L, y, q):
    pre = f"{y}0{q}_"; c = [x for x in L if x[0].startswith(pre)]
    for want in ("AI1", "AI3", "AI2"):   # 合併優先，沒有合併才用個別／個體
        h = [x for x in c if re.search(want + r"\.pdf$", x[0], re.I)]
        if h: return h[-1][0]
    h = [x for x in c if not re.search(r"A(IA|IB|IC|E\w)\.pdf$", x[0], re.I) and "英文" not in x[1]]
    return h[0][0] if h else None
def read(b, qu):
    import pymupdf
    d = pymupdf.open(stream=b, filetype="pdf"); sq = lambda s: re.sub(r"\s+", "", s or "")
    keep = {}; chars = 0; cnt = {}; bs = 0; units = []
    for i, p in enumerate(d):
        x = p.get_text("text", sort=True) or ""; z = sq(x); chars += len(z)
        for w in ("合約負債", "預收貨款", "預收款", "暫收款", "保險合約負債", "合約資產"): cnt[w] = cnt.get(w, 0) + z.count(w)
        for u in re.findall(r"(?:單位|金額)[^。]{0,24}?(?:仟元|千元|百萬元|新[台臺]幣元)", z): units.append([i + 1, u[:40]])
        face = bs < 3 and "資產負債表" in z and re.search("流動負債", z) and re.search("負債(總計|合計|總額)", z)
        if face: bs += 1
        if face or "合約負債" in z or "contractliabilit" in z.lower(): keep[i + 1] = x[:14000]
    ks = sorted(keep)
    qu.put({"pages": len(d), "chars": chars, "cnt": cnt, "units": units[:12], "d": [[k, keep[k]] for k in ks[:40]]})
def read_safe(b):
    qu = mp.Queue(); p = mp.Process(target=read, args=(b, qu)); p.start()
    try:
        for _ in range(180):
            try: return qu.get(timeout=1)
            except queue.Empty:
                if not p.is_alive(): break
        return {"error": f"PDF 解析失敗 exit={p.exitcode}"}
    finally:
        p.join(5)
        if p.is_alive(): p.kill()
def main():
    FIN = ("金融", "銀行", "保險", "證券", "金控", "票券")
    rows = [r for r in json.loads((ROOT / "codes.json").read_text()) if r["blank"]]
    f = ROOT / "tools" / "only.txt"
    if f.exists(): only = f.read_text().split(); rows = [r for r in rows if r["c"] in only] + [r for r in json.loads((ROOT / "codes.json").read_text()) if not r["blank"] and r["c"] in only]
    rows.sort(key=lambda r: (any(h in str(r["i"]) for h in FIN), r["c"] != "2317", -(r["cap"] or 0) * (0.2 if r["m"] == "esb" else 1)))
    done = lambda p: p.exists() and '"retry"' not in p.read_text()[:200]
    jobs = [(r["c"], ESB if r["m"] == "esb" else PER, "pdf") for r in rows]
    ctl = [(c, PER, "pdf-control") for c in (ROOT / "tools/control.txt").read_text().split()]   # 主表已有數字的公司，用來驗證讀法
    ext = [(*x.split(":"), "pdf") for x in (ROOT / "tools/extra.txt").read_text().split()]
    jobs = ext[:10] + ctl + jobs + ext[10:]
    jobs = [(c, per, RAW / k / per / f"{c}.json") for c, per, k in jobs]
    t0 = time.monotonic(); n = 0; hits = 0; bad = 0
    f = ROOT / "tools/shots.txt"      # 附註表在 PDF 裡是圖片、沒有文字：存那一頁的畫面，人工讀
    for x in (f.read_text().split() if f.exists() else []):
        c, per, pg = x.split(":"); o = RAW / "shots" / f"{c}-{per}-{pg}.png"; o.parent.mkdir(exist_ok=True)
        if o.exists() or time.monotonic() - t0 > MIN * 60: continue
        try:
            import pymupdf
            fn = json.loads((RAW / "pdf" / per / f"{c}.json").read_text())["file"]; listing(c, int(per[:4]))
            pymupdf.open(stream=pdf(c, fn), filetype="pdf")[int(pg) - 1].get_pixmap(dpi=100, colorspace=pymupdf.csGRAY).save(o); print("畫面", x, flush=True)
        except (RuntimeError, Throttled) as e: print("畫面失敗", x, str(e)[:100], flush=True); break
    for c, per, p in jobs:
        y, q = int(per[:4]), int(per[5]); p.parent.mkdir(parents=True, exist_ok=True)
        if done(p): continue
        tries = 0
        while time.monotonic() - t0 < MIN * 60:
            w = time.monotonic()
            try:
                L = listing(c, y); fn = pick(L, y, q)
                if not fn: p.write_text(json.dumps({"none": True, "list": L}, ensure_ascii=False)); print(c, "沒有這一期", flush=True); break
                b = pdf(c, fn); res = read_safe(b)
                p.write_text(json.dumps({"file": fn, "size": len(b), "list": [x for x in L if x[0].startswith(per[:4] + "0" + per[5])], **res}, ensure_ascii=False, separators=(",", ":")))
                n += 1; hits = bad = 0; print(c, fn, len(b), res.get("chars"), (res.get("cnt") or {}).get("合約負債"), f"{time.monotonic()-w:.0f}s", flush=True); break
            except Throttled as e:
                hits += 1; st["gap"] = min(20, st["gap"] * 1.25); print("限流", c, str(e)[:80], "gap", round(st["gap"], 1), flush=True); time.sleep(min(900, 90 * hits))
            except RuntimeError as e:
                tries += 1; print(c, "錯誤", str(e)[:140], flush=True)
                if tries >= 2: p.write_text(json.dumps({"retry": str(e)[:140]}, ensure_ascii=False)); bad += 1; break
                time.sleep(20)
        if bad >= 6: print("連續失敗，這一輪先停"); time.sleep(300); break
        if time.monotonic() - t0 >= MIN * 60: break
    STATE.write_text(json.dumps(st))
    left = sum(1 for _, _, p in jobs if not p.exists())
    print(f"本輪 {n} 剩 {left} gap {st['gap']:.1f}", flush=True)
if __name__ == "__main__": main()
