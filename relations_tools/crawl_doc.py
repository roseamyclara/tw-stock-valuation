"""逐檔讀年報「前十大股東」（上市櫃：獨立申報的關係表 F17；興櫃：股東會年報 F04）。只留相關表格的儲存格。
官方站台有下載量限制：全程單線、每次請求間隔 GAP 秒，被擋就停下來等並放慢，不換路徑。可接續。"""
import json, multiprocessing as mp, pathlib, re, sys, time, requests, pymupdf
from doc import Doc
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "relations_raw" / "top10"; OUT.mkdir(parents=True, exist_ok=True)
MIN = float(sys.argv[1]) if len(sys.argv) > 1 else 30
STATE = ROOT / "relations_raw" / "doc_state.json"
st = json.loads(STATE.read_text()) if STATE.exists() else {"gap": 3.0}
D = Doc(gap=st["gap"])
sq = lambda s: re.sub(r"\s+", "", s or "")
def tables(b, annual):
    d = pymupdf.open(stream=b, filetype="pdf"); out = []; txt = 0
    pages = range(len(d))
    if annual:
        ks = set()
        for i in pages:
            t = sq(d[i].get_text()); txt += len(t)
            if t.count("...") > 5 or t.count("…") > 5: continue
            if re.search("前十名之股東|前十大股東|法人股東之主要股東|主要股東為法人", t): ks |= {i, min(i + 1, len(d) - 1)}
        pages = sorted(ks)[:16]
    for i in pages:
        p = d[i]; t = p.get_text(); txt += 0 if annual else len(sq(t))
        tb = [[[sq(c) for c in r] for r in x.extract()] for x in p.find_tables().tables]
        out.append({"p": i + 1, "t": tb, "x": p.get_text("text", sort=True)[:6000]})
    return {"pages": len(d), "chars": txt, "d": out}
def tables2(b, annual):
    """備用解析：pymupdf 當掉的檔案改用 pdfplumber。"""
    import io, pdfplumber
    out = []; txt = 0
    with pdfplumber.open(io.BytesIO(b)) as d:
        n = len(d.pages); ks = set(range(n)); T = {}
        if annual:
            ks = set(); m = pymupdf.open(stream=b, filetype="pdf")
            for i in range(n):
                t = sq(m[i].get_text()); txt += len(t)
                if t.count("...") > 5 or t.count("…") > 5: continue
                if re.search("前十名之股東|前十大股東|法人股東之主要股東|主要股東為法人", t): ks |= {i, min(i + 1, n - 1)}
        for i in sorted(ks)[:16]:
            p = d.pages[i]; t = p.extract_text() or ""; txt += 0 if annual else len(sq(t))
            out.append({"p": i + 1, "t": [[[sq(c) for c in r] for r in x] for x in p.extract_tables()], "x": t[:6000]})
    return {"pages": n, "chars": txt, "d": out, "by": "pdfplumber"}
def _child(b, annual, q, alt):
    q.put((tables2 if alt else tables)(b, annual))
def tables_safe(b, annual):
    try: return tables_run(b, annual, False)
    except ValueError: return tables_run(b, annual, True)
def tables_run(b, annual, alt):
    """PDF 解析放在子行程：個別檔案會讓解析程式當掉，不能拖垮整輪。"""
    q = mp.Queue(); p = mp.Process(target=_child, args=(b, annual, q, alt)); p.start()
    out = None; t = time.monotonic()
    while out is None and time.monotonic() - t < 120:
        try: out = q.get(timeout=1)
        except Exception:
            if not p.is_alive(): break
    p.join(5)
    if p.is_alive(): p.kill()
    if out is None: raise ValueError(f"PDF 解析失敗 exit={p.exitcode}{' 兩種方法' if alt else ''}")
    return out
def agm():
    cache = ROOT / "relations_raw" / "agm.json"
    if cache.exists(): return json.loads(cache.read_text())
    out = {}
    for u in ("https://openapi.twse.com.tw/v1/opendata/t187ap41_L", "https://www.tpex.org.tw/openapi/v1/t187ap41_O"):
        try:
            for r in requests.get(u, timeout=60).json():
                r = {k.strip(): str(v).strip() for k, v in r.items()}
                c = r.get("公司代號") or r.get("SecuritiesCompanyCode"); k = next((k for k in r if "開會日期" in k or "股東會日期" in k or "股東常會" in k and "日期" in k), None)
                if not out: print("AGM 欄位", list(r), flush=True)
                v = re.sub(r"\D", "", r.get(k or "", ""))
                if len(v) == 7: out.setdefault(c, []).append(str(int(v[:3]) + 1911) + v[3:])
        except Exception as e: print("AGM", e)
        time.sleep(4)
    if len(out) > 1900: cache.write_text(json.dumps(out))
    return out
LOG = []
def unread(d):
    """掃描圖檔，或字型沒有對照表、讀出來是亂碼。"""
    return d.get("chars", 999) < 120 or not re.search("持有|股份|股東", sq("".join(x["x"] for x in d.get("d", []))))
def one(code, m, dates):
    kind = "F04" if m == "esb" else "F17"
    if m != "esb":
        for dt in dates.get(code, []):
            if not dt.startswith("2026"): continue
            fn = f"2026_{code}_{dt}F17.pdf"
            try: return fn, D.pdf(code, fn), kind
            except RuntimeError as e:
                if not str(e).startswith("no pdf link"): raise
                if "量" in str(e) or "稍後" in str(e): raise RuntimeError("throttled " + str(e))
    L = D.listing(code, 115)
    fs = [x[0] for x in L if re.search(kind + r"\.pdf$", x[0], re.I)]
    if not fs and kind == "F17": kind = "F04"; fs = [x[0] for x in L if re.search(r"F04\.pdf$", x[0], re.I)]
    if not fs: return None, None, kind
    return fs[-1], D.pdf(code, fs[-1]), kind
def main():
    try: import pdfplumber
    except ImportError: import subprocess; subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pdfplumber"], check=False)
    rows = json.loads((ROOT / "docs/data/latest.json").read_text())
    rows.sort(key=lambda r: -(r.get("cap") or 0))
    k = {"e": 0, "x": 0}
    for r in rows:   # 興櫃 1 檔、上市櫃 4 檔交錯，各自市值大的先
        e = "e" if r["m"] == "esb" else "x"; k[e] += 1; r["_o"] = k[e] * (4 if e == "e" else 1)
    rows.sort(key=lambda r: r["_o"])
    f = ROOT / "relations_tools/first.txt"; first = f.read_text().split() if f.exists() else []
    rows.sort(key=lambda r: r["c"] not in first)   # 指定的先抓
    dates = agm(); print("AGM", len(dates), flush=True)
    t0 = time.monotonic(); n = 0; streak = 0; ok = 0
    for r in rows:
        if time.monotonic() - t0 > MIN * 60: break
        code = r["c"]; p = OUT / f"{code}.json"
        if p.exists() and (lambda d: d.get("kind") == "F17" and unread(d) and not d.get("scan"))(json.loads(p.read_text())): p.unlink()
        if p.exists() and ("exit=-11" not in p.read_text()[:200] or "兩種方法" in p.read_text()[:200]) and "Connection aborted" not in p.read_text()[:200]: continue
        while True:
            if time.monotonic() - t0 > MIN * 60: break
            try:
                w = time.monotonic(); fn, b, kind = one(code, r["m"], dates); w2 = time.monotonic()
                rec = {"none": True} if not b else {"file": fn, "kind": kind, **tables_safe(b, kind == "F04")}
                if b and kind == "F17" and unread(rec):   # 掃描圖檔：改讀同一場股東會的年報
                    fs = [x[0] for x in D.listing(code, 115) if re.search(r"F04\.pdf$", x[0], re.I)]
                    if fs:
                        b = D.pdf(code, fs[-1]); rec = {"file": fs[-1], "kind": "F04", "scan": True, **tables_safe(b, True)}
                    else: rec["scan"] = True
                p.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":"))); n += 1; ok += 1; streak = 0
                LOG.append(f"{code} {kind} {len(b or b'')} 抓 {w2-w:.1f}s 解析 {time.monotonic()-w2:.1f}s")
                break
            except RuntimeError as e:
                s = str(e); streak += 1
                if "throttl" in s or "量" in s or "稍後" in s:
                    LOG.append(f"{code} 限流 {s[-60:]}"); print(f"被限流：{code}，之前連續成功 {ok}，gap {D.gap:.1f}", flush=True); ok = 0
                    D.gap = min(20, D.gap * 1.3); time.sleep(min(900, 90 * streak))
                else:
                    print(code, s, flush=True)
                    if streak >= 2: p.write_text(json.dumps({"error": s[:120]}, ensure_ascii=False)); streak = 0; break
            except Exception as e:
                print(code, "parse", repr(e)[:150], flush=True); p.write_text(json.dumps({"error": repr(e)[:160] if "Connection" not in repr(e) else "conn"}, ensure_ascii=False)); break
        if time.monotonic() - t0 > MIN * 60: break
    (ROOT / 'relations_raw' / 'log-doc.txt').write_text('\n'.join(LOG))
    STATE.write_text(json.dumps({"gap": D.gap}))
    print("doc 本輪", n, "剩", sum(1 for r in rows if not (OUT / f"{r['c']}.json").exists()), "gap", round(D.gap, 1), flush=True)
if __name__ == "__main__": main()
