"""backfill_tdcc 的離線測試（不連網）。

查詢頁的 HTML 是依公開教學文章描述的結構合成的（欄位名稱、表格 class），
不是集保真實頁面的存檔；第一次正式執行前請先小量試跑。

    python test_backfill_tdcc.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from scrapling.parser import Selector

import backfill_tdcc as T
import build_tdcc as B

fails: list[str] = []


def check(name: str, got, want) -> None:
    if got == want:
        print(f"  ok   {name}")
    else:
        fails.append(f"{name}: got {got!r}, want {want!r}")
        print(f"  FAIL {name}: got {got!r}, want {want!r}")


# 2330 2026-09-04 的分級（同 test_tdcc.py 的真實節錄）
LEVELS = [
    ("1", "1-999", 2503823, 292113655), ("2", "1,000-5,000", 452850, 865639675),
    ("3", "5,001-10,000", 52812, 377844412), ("4", "10,001-15,000", 17485, 214547796),
    ("5", "15,001-20,000", 8069, 141832361), ("6", "20,001-30,000", 7806, 190933430),
    ("7", "30,001-40,000", 3670, 127416290), ("8", "40,001-50,000", 2031, 91540830),
    ("9", "50,001-100,000", 4087, 285167033), ("10", "100,001-200,000", 2058, 287840913),
    ("11", "200,001-400,000", 1305, 364898550), ("12", "400,001-600,000", 585, 284716809),
    ("13", "600,001-800,000", 353, 246529761), ("14", "800,001-1,000,000", 208, 186039448),
    ("15", "1,000,001以上", 1485, 21975309104),
]


def page(selected: str = "20260904", token: str = "tok-2", table: bool = True, extra: str = "") -> Selector:
    rows = "".join(
        f"<tr><td>{s}</td><td>{lab}</td><td>{p:,}</td><td>{sh:,}</td><td>1.00</td></tr>"
        for s, lab, p, sh in LEVELS
    )
    rows += "<tr><td>16</td><td>差異數調整（說明4）</td><td>0</td><td>0</td><td>0.00</td></tr>"
    rows += "<tr><td></td><td>合　計</td><td>3,058,627</td><td>25,932,370,067</td><td>100.00</td></tr>"
    opts = "".join(
        f'<option value="{d}"{" selected" if d == selected else ""}>{d}</option>'
        for d in ("20260911", "20260904", "20260828")
    )
    tbl = (f'<table class="table"><thead><tr><th>序</th><th>持股/單位數分級</th><th>人數</th>'
           f"<th>股數/單位數</th><th>占集保庫存數比例 (%)</th></tr></thead><tbody>{rows}</tbody></table>"
           if table else "")
    html = f"""<html><body><form id="form1" action="/portal/zh/smWeb/qryStock" method="post">
<input type="hidden" name="method" value="submit">
<input type="hidden" name="firDate" value="20260911">
<input type="hidden" name="SYNCHRONIZER_URI" value="/portal/zh/smWeb/qryStock">
<input type="hidden" name="SYNCHRONIZER_TOKEN" value="{token}">
<select id="scaDate" name="scaDate">{opts}</select></form>{tbl}{extra}</body></html>"""
    return Selector(html)


print("表單")
f = T.parse_form(page())
check("token", f["token"], "tok-2")
check("firDate", f["firDate"], "20260911")
check("週次清單（新到舊）", f["dates"], ["20260911", "20260904", "20260828"])
check("選取的週次", f["selected"], "20260904")

print("\n結果表")
lv = T.parse_table(page())
check("分級數（1~15、16、17）", len(lv), 17)
check("合計", lv["17"], (3058627, 25932370067))
check("分級 15", lv["15"], (1485, 21975309104))
row = B.weekly_row("2026-09-04", lv, None)
cols = dict(zip(B.WEEKLY_COLS, row))
check("400 張以上%（與開放資料同口徑）", cols["p400"], 87.51)
check("1000 張以上人數", cols["n1000"], 1485)
check("總張數", cols["lots"], 25932370)
check("沒有表格時為空", T.parse_table(page(table=False)), {})

print("\n被擋就停")
for name, status, text in [
    ("HTTP 429", 429, "<html></html>"),
    ("HTTP 403", 403, "<html></html>"),
    ("驗證碼", 200, "<html>請輸入驗證碼</html>"),
    ("Cloudflare", 200, "<html><title>Just a moment...</title></html>"),
]:
    try:
        T.check_page(status, text)
        check(name, "沒擋", "Blocked")
    except T.Blocked:
        check(name, "Blocked", "Blocked")
try:
    T.check_page(200, "<html>正常頁</html>")
    check("正常頁不擋", True, True)
except T.Blocked:
    check("正常頁不擋", False, True)


print("\napply：只補缺的週次，不蓋掉已有完整列")
with tempfile.TemporaryDirectory() as tmp:
    B.WEEKLY_DIR = Path(tmp)
    full = B.weekly_row("2026-09-11", lv, 1200.0)
    T.write_json(Path(tmp) / "2330.json", {"c": "2330", "cols": B.WEEKLY_COLS, "w": [
        ["2026-09-04", None, None, 87.0] + [None] * 7,  # 只有 400 張%（舊歷史）
        full,
    ]})
    fake = list(full)
    fake[1] = 1  # 若被拿去覆蓋就看得出來
    cache = Path(tmp) / "cache.json"
    T.write_json(cache, {"rows": {"2330": [row, fake]}, "empty": {}})

    class A:  # noqa: D401 - 模擬 argparse
        pass
    a = A()
    a.cache = str(cache)
    T.apply(a)
    doc = T.read_json(Path(tmp) / "2330.json")
    by = {r[0]: r for r in doc["w"]}
    check("週數", len(doc["w"]), 2)
    check("09-04 補成完整列", by["2026-09-04"][1], 25932370)
    check("09-11 已有完整列，不被覆蓋", by["2026-09-11"][1], full[1])
    check("full_days", T.full_days("2330"), {"2026-09-04", "2026-09-11"})

print("\n查詢流程（假的連線）")


class FakeResp:
    def __init__(self, sel, status=200):
        self._sel, self.status = sel, status
        self.html_content = sel.html_content

    def __getattr__(self, k):
        return getattr(self._sel, k)


class FakeSession:
    def __init__(self, posts):
        self.posts, self.sent = list(posts), []

    def get(self, url, **kw):
        return FakeResp(page(selected="20260911", token="tok-1", table=False))

    def post(self, url, data=None, **kw):
        self.sent.append(dict(data))
        return self.posts.pop(0)


c = T.Client.__new__(T.Client)
c.delay, c.form, c.requests, c._last = 0, {}, 0, 0.0
c.s = FakeSession([
    FakeResp(page(selected="20260904", token="tok-2")),
    FakeResp(page(selected="20260828", token="tok-3", table=False, extra="<p>查無此資料</p>")),
    FakeResp(page(selected="20260911", token="tok-4")),
    FakeResp(Selector("<html>請輸入驗證碼</html>")),
])
check("第一週有資料", c.query("2330", "20260904")["17"][1], 25932370067)
check("第一次用 GET 拿到的 token", c.s.sent[0]["SYNCHRONIZER_TOKEN"], "tok-1")
check("送出的欄位", (c.s.sent[0]["scaDate"], c.s.sent[0]["sqlMethod"], c.s.sent[0]["stockNo"]),
      ("20260904", "StockNo", "2330"))
check("查無資料回 None", c.query("2330", "20260828"), None)
check("第二次沿用回應裡的新 token", c.s.sent[1]["SYNCHRONIZER_TOKEN"], "tok-2")
try:
    c.query("2330", "20260904")
    check("回應週次不符就停", "沒擋", "Blocked")
except T.Blocked:
    check("回應週次不符就停", "Blocked", "Blocked")
try:
    c.query("2330", "20260904")
    check("驗證碼就停", "沒擋", "Blocked")
except T.Blocked:
    check("驗證碼就停", "Blocked", "Blocked")

print("\nfetch：由新往舊，查到第一個查無資料就停；開放資料有的週查無就當成失效")
with tempfile.TemporaryDirectory() as tmp:
    B.WEEKLY_DIR = Path(tmp) / "weekly"
    T.CACHE = Path(tmp) / "cache.json"
    T.write_json(B.WEEKLY_DIR / "1234.json", {"c": "1234", "cols": B.WEEKLY_COLS, "w": [
        ["2026-09-11", None, None, 50.0] + [None] * 7]})

    class FakeClient:
        answers: dict = {}

        def __init__(self, delay):
            self.form, self.requests, self.asked = {}, 0, []

        def load(self):
            self.form = {"dates": ["20260911", "20260904", "20260828", "20260821"]}
            return self.form

        def query(self, code, d):
            self.requests += 1
            self.asked.append((code, d))
            return FakeClient.answers.get((code, d))

        def close(self):
            pass

    real = T.Client
    T.Client = FakeClient
    try:
        class Args:
            codes, industry, weeks, delay, max_minutes = "1234 5678", "", 52, 1, 10
        FakeClient.answers = {("1234", "20260911"): lv, ("1234", "20260904"): lv,
                              ("5678", "20260911"): lv}
        check("正常結束", T.fetch(Args()), 0)
        cache = T.read_json(T.CACHE)
        check("1234 補到兩週", [r[0] for r in cache["rows"]["1234"]], ["2026-09-11", "2026-09-04"])
        check("1234 更舊的記為查無", cache["empty"]["1234"], ["2026-08-28", "2026-08-21"])
        check("5678 只補一週", len(cache["rows"]["5678"]), 1)

        T.CACHE.unlink()
        FakeClient.answers = {}
        Args.codes = "1234"
        check("開放資料有的週查無就停（回傳 2）", T.fetch(Args()), 2)
    finally:
        T.Client = real

print("\n代號清單")
check("指定代號在前、去重", T.pick_codes("6945, 6696 6945", "")[:2], ["6945", "6696"])
bio = T.pick_codes("6945 6696", "生技醫療業")
check("產業清單接在後面", bio[:2], ["6945", "6696"])
check("產業清單不重複", len(bio), len(set(bio)))

print()
if fails:
    print(f"{len(fails)} 項失敗")
    sys.exit(1)
print("全部通過")
