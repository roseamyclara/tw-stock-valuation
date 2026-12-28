"""國發基金季報（官方 PDF）：115 年第 1～3 季的直接投資事業表。只留文字與表格。"""
import json, pathlib, re, time, html, requests, pymupdf
OUT = pathlib.Path(__file__).resolve().parent.parent / "relations_raw" / "fund"; OUT.mkdir(parents=True, exist_ok=True)
S = requests.Session(); S.headers.update({"User-Agent": "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
log = []
def go(u):
    time.sleep(5)
    try: r = S.get(u, timeout=90); log.append(f"{r.status_code} {len(r.content)} {r.headers.get('Content-Type')} {r.url[:160]}"); return r
    except requests.RequestException as e: log.append(f"{str(e)[:160]} {u[:80]}")
r = go("https://www.df.gov.tw/News8.aspx?n=8E4C170307591F0D&sms=381E6A4B24198AD8")
seen = 0
if r is not None and r.ok:
    for a, t in re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
        t = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", html.unescape(t))).strip(); a = html.unescape(a)
        attr = re.search(r"\d+年第?\s*\d\s*季", t)
        if attr and "HitCount" in a and seen < 4:
            p = go(requests.compat.urljoin(r.url, a)); seen += 1; k = re.sub(r"\D", "", attr[0])
            if p is not None and p.content[:4] == b"%PDF":
                d = pymupdf.open(stream=p.content, filetype="pdf")
                (OUT / f"df-{k}.json").write_text(json.dumps({"title": t, "url": p.url, "pages": [{"x": g.get_text("text", sort=True), "t": [x.extract() for x in g.find_tables().tables]} for g in d]}, ensure_ascii=False))
                log.append(f"{k} {len(d)} 頁")
(OUT / "log.txt").write_text("\n".join(log)); print("\n".join(log))
