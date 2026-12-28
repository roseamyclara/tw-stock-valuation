"""暫時用：單查幾家公司的公司基本資料（公開資訊觀測站）。不合併進主線。"""
import pathlib, sys, time, re, html
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
from util import session
out = pathlib.Path("capital_raw/mops"); out.mkdir(parents=True, exist_ok=True)
for c in "1101 4804 1589 2314 3659 6599 7752 8183 6533 9110".split():
    try:
        r = session().post("https://mopsov.twse.com.tw/mops/web/ajax_t05st03", timeout=30, data={
            "encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "queryName": "co_id",
            "inpuType": "co_id", "TYPEK": "all", "co_id": c})
        r.encoding = "utf-8"
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", "", r.text))))
        (out / f"{c}.txt").write_text(t)
        print(c, r.status_code, len(t), t[:200])
    except Exception as e:
        print(c, "FAIL", e)
    time.sleep(6)
# Mon Dec 28 17:04:19 UTC 2026 用正式程式跑一次
