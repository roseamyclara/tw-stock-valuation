"""暫時的查核（只讀，不寫任何檔案）：法說會一覽表與重大訊息能往回查多久、舊簡報還抓不抓得到。"""
import json, re, sys, time
import pymupdf
import requests
from build_conferences import URL, parse_listing
S = requests.Session()
S.headers["User-Agent"] = "tw-stock-valuation/conferences (+https://roseamyclara.github.io/tw-stock-valuation/)"
THEMES = json.load(open("new_area_themes.json", encoding="utf-8"))["themes"]
def post(url, **body):
    time.sleep(2)
    base = {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1"}
    try:
        r = S.post(url, data={**base, **body}, timeout=40); r.encoding = "utf-8"
        return r.status_code, r.text
    except Exception as e: return 0, repr(e)
def listing(y, m="", market="sii", co=""):
    code, t = post(URL, TYPEK=market, year=str(y - 1911), month=m, co_id=co)
    return code, parse_listing(t), t
def pdf(name):
    time.sleep(2)
    try:
        r = S.get("https://mopsov.twse.com.tw/nas/STR/" + name, timeout=60)
        if r.status_code != 200 or not r.content.startswith(b"%PDF"): return r.status_code, len(r.content), None
        d = pymupdf.open(stream=r.content, filetype="pdf")
        return 200, len(r.content), [p.get_text() for p in d]
    except Exception as e: return repr(e)[:80], 0, None
def themes(pages):
    t = re.sub(r"\s+", "", "\n".join(pages)); return [x["tag"] for x in THEMES if any(re.search(p, t, re.I) for p in x["patterns"])]
part = sys.argv[1]
if part == "list":
    for y in range(2008, 2027):
        out = []
        for mk in ("sii", "otc", "rotc"):
            for m in ("05", "11"):
                c, rows, t = listing(y, m, mk)
                out.append(f"{mk}{m} {c}:{len(rows)}場/{sum(1 for r in rows if r[2])}份")
                if y in (2010, 2013, 2016, 2019, 2022) and m == "11" and mk != "rotc":
                    f = next((r for r in rows if r[2]), None)
                    if f:
                        s, n, pg = pdf(f[2]); print("   PDF", f[0], f[1], f[2], s, n, pg and (len(pg), sum(map(len, pg)), themes(pg)))
        print(y, " | ".join(out), flush=True)
elif part == "company":
    for co, mk in (("3017", "sii"), ("6209", "sii"), ("2486", "sii"), ("8932", "otc")):
        ev = []
        for y in range(2014, 2027):
            c, rows, t = listing(y, "", mk, co)
            ev += [r for r in rows if r[0] == co]
            if y == 2024: print(co, y, c, len(rows), re.sub(r"<[^>]+>|\s+", " ", t)[:160])
        ev.sort(key=lambda r: r[1]); print("==", co, len(ev), "場，最早", ev[:1])
        seen, done = {}, set()
        for r in ev:
            if not r[2] or r[2] in done: continue
            done.add(r[2]); s, n, pg = pdf(r[2])
            if not pg: print("  ", r[1], r[2], s, n); continue
            tg = themes(pg); new = [x for x in tg if x not in seen]
            for x in new: seen[x] = r[1]
            print("  ", r[1], f"{n//1024}KB {len(pg)}頁 {sum(map(len, pg))}字 新出現:{'、'.join(new)}", flush=True)
else:
    for path in ("ajax_t05st01", "ajax_t05st02", "ajax_t05sr01_1"):
        u = "https://mopsov.twse.com.tw/mops/web/" + path
        for y in (2008, 2014, 2019, 2024, 2026):
            q = dict(TYPEK="all", year=str(y - 1911), month="05", day="10") if path == "ajax_t05st02" else dict(TYPEK="all", co_id="3017", year=str(y - 1911), month="", b_date="", e_date="")
            c, t = post(u, **q); txt = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S); txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt))
            print(path, y, c, len(t), t.count("<tr"), txt[:500], flush=True)
    for u in ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_R"):
        time.sleep(4)
        try: r = S.get(u, timeout=40); j = r.json(); print(u, r.status_code, len(r.content), len(j), json.dumps(j[0], ensure_ascii=False)[:900])
        except Exception as e: print(u, repr(e)[:200])
