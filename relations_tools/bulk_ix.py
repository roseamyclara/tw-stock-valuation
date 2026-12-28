"""用官方「財務報表整包下載」的 zip 補齊還沒抓到的公司，不必逐檔連線。"""
import collections, json, re, time, zipfile, requests
from concurrent.futures import ProcessPoolExecutor
from crawl_ix import OUT, ROOT, parse
S = requests.Session(); S.headers.update({"User-Agent": "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)"})
LOG = []
def log(*a): LOG.append(" ".join(map(str, a))); print(LOG[-1], flush=True); (ROOT / "relations_raw" / "log-bulk.txt").write_text("\n".join(LOG))
def get(y, q):
    p = f"/tmp/{y}Q{q}.zip"
    for a in range(4):
        time.sleep(5 + 60 * a); w = time.monotonic()
        try:
            with S.get("https://mopsov.twse.com.tw/server-java/FileDownLoad", params={"step": 9, "functionName": "show_file2", "fileName": f"tifrs-{y}Q{q}.zip", "filePath": f"/ifrs/{y}/"}, stream=True, timeout=120) as r:
                n = 0
                with open(p, "wb") as f:
                    for b in r.iter_content(1 << 20): f.write(b); n += len(b)
            log(y, q, r.status_code, r.headers.get("Content-Type"), n, f"{time.monotonic()-w:.0f}s")
            if zipfile.is_zipfile(p): return p
            log("不是 zip", open(p, "rb").read(200))
        except requests.RequestException as e: log(y, q, str(e)[:120])
def work(a):
    p, name, code, y, q, rid = a
    b = zipfile.ZipFile(p).read(name)
    try: t = b.decode("utf-8")
    except UnicodeDecodeError: t = b.decode("big5hkscs", "replace")
    if "<ix:non" not in t: return code, None
    return code, {"period": f"{y}Q{q}", "report": rid, "bulk": name.split("/")[-1], **parse(t, y, q)}
def main():
    codes = {r["c"] for r in json.loads((ROOT / "docs/data/latest.json").read_text())}
    for y, q in ((2026, 3), (2026, 2), (2025, 4)):
        need = {c for c in codes if not (OUT / f"{c}.json").exists() or '"none":true' in (OUT / f"{c}.json").read_text()}
        log(y, q, "還缺", len(need))
        if not need: break
        p = get(y, q)
        if not p: continue
        names = zipfile.ZipFile(p).namelist(); log("檔數", len(names), names[:6], collections.Counter(re.sub(r"\d{4}\w*", "#", n) for n in names).most_common(12))
        best = {}
        for n in names:
            m = re.search(r"-(cr|ir|er)\d*-(\d{4}\w*)-", n)
            if not m or m[2] not in need: continue
            rank = {"cr": 0, "ir": 1, "er": 1}[m[1]]
            if m[2] not in best or rank < best[m[2]][0]: best[m[2]] = (rank, n)
        ok = 0
        with ProcessPoolExecutor(4) as ex:
            for code, res in ex.map(work, [(p, n, c, y, q, "CA"[k]) for c, (k, n) in best.items()], chunksize=8):
                if res: (OUT / f"{code}.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"))); ok += 1
        log("對到", len(best), "寫出", ok)
if __name__ == "__main__": main()
