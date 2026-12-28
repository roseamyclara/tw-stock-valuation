"""看官方「財務報表整包下載」頁列了哪些檔、多大。只讀，不下載整包。"""
import pathlib, re, time, requests
OUT = pathlib.Path(__file__).resolve().parent.parent / "relations_raw" / "probe3"; OUT.mkdir(parents=True, exist_ok=True)
S = requests.Session(); S.headers.update({"User-Agent": "tw-stock-valuation/relations (+https://roseamyclara.github.io/tw-stock-valuation/)", "Accept-Language": "zh-TW,zh;q=0.9"})
B = "https://mopsov.twse.com.tw"; log = []
def go(name, m, u, **k):
    time.sleep(6)
    try:
        r = S.request(m, B + u, timeout=60, **k); t = r.content.decode("utf-8", "replace")
        log.append(f"{name} {r.status_code} {len(r.content)} {r.headers.get('Content-Type')}"); (OUT / f"{name}.html").write_text(t[:200000]); return t
    except requests.RequestException as e: log.append(f"{name} {str(e)[:120]}"); return ""
t = go("t203sb02", "GET", "/mops/web/t203sb02")
for act in dict.fromkeys(re.findall(r'action=[\'"]([^\'"]*t203sb02[^\'"]*)', t)): log.append("form " + act)
t = go("ajax", "POST", "/mops/web/ajax_t203sb02", data={"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "TYPEK": "sii"})
log += [x[:300] for x in re.findall(r'<a [^>]*>|<input[^>]*>|onclick=.{0,200}', t)][:80]
(OUT / "log.txt").write_text("\n".join(log)); print("\n".join(log))
