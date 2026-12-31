"""三大法人買賣超與融資融券餘額：個股詳細頁 K 線圖最下面那張圖用。上市、上櫃；興櫃沒有官方資料。

來源（都是官方的「全市場單日」報表，一次請求一天，不逐檔查）
    上市法人  www.twse.com.tw  T86（三大法人買賣超日報）                        2012-05-02 起
              TWT38U、TWT44U、TWT43U（外資、投信、自營商買賣超彙總表，一天三次請求）2004-12-17 起
    上市信用  www.twse.com.tw  MI_MARGN（融資融券彙總）                         2001-01-01 起
    上櫃法人  www.tpex.org.tw  insti/dailyTrade（三大法人買賣明細資訊）          2014-12-01 起
              www.tpex.org.tw  insti/dailyTradeHis（同一份報表的舊格式）         2007-04-23 起
              hist.tpex.org.tw 歷史資料查詢頁的每日網頁檔                        2004-06-01 起
    上櫃信用  www.tpex.org.tw  margin/balance（融資融券餘額）                    2007-01-02 起
              hist.tpex.org.tw 歷史資料查詢頁的每日網頁檔                        2003-08-01 起
    外資用「不含外資自營商」那一欄（外資自營商已算在自營商裡），三者相加就是官方的三大法人合計；
    解析時逐列核對這個加總，融資融券逐列核對「前日餘額＋買賣－償還＝今日餘額」。

輸出 docs/data/chips/（前端 docs/assets/chips.js 讀取）
    index.json          {asOf: {f, m}, start: {市場: {f, m}}, years, ver, noBase, done, pending}
                         pending：還沒補到官方起點的市場種類（lf、lm、of、om），前端說「還在補」而不是「官方沒有」
    d/<代號>.json        今年以前的全部日子；只有補歷史時才寫，每日更新不動它
    y/<年>/<前兩碼>.json  {s: {代號: 同一種格式}}；每日更新只改寫當年這一層
    一檔 = {t, f, i, d, m, s}，每欄一個壓縮字串（pack），每個元素是一個交易日：
        t 日期間隔  f 外資  i 投信  d 自營商（買賣超，張，零股四捨五入）
        m 融資餘額  s 融券餘額（張，存與前一筆的差）
    官方沒有那天的資料、或不在融資融券名單上的是空值，不是 0。

用法
    python chips.py daily                                   每日更新：補最近幾天還沒定案的
    python chips.py fetch --market l|o [--max-minutes 330]   補歷史：由新到舊存進 chips_raw/，可中斷續跑
    python chips.py build                                   把 chips_raw/ 整理成 docs/data/chips/

交易日與每檔當天在哪個市場都以 K 線資料（docs/data/kline/）為準，所以要排在 kline.py 後面。
抓取方式與 kline.py 相同：Scrapling 的一般 HTTP 請求，一次一個、固定間隔，被限流就放慢或收工。
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import kline as K
from util import DATA_DIR, ROOT, log, now_taipei, num, read_json, write_json

OUT = DATA_DIR / "chips"
RAW = ROOT / "chips_raw"
KINDS = {"f": "法人買賣超", "m": "融資融券"}
START = {"lf": "2004-12-17", "lm": "2004-02-11", "of": "2004-06-01", "om": "2003-08-01"}   # 上市信用更早的對不到 K 線
T86_FROM = "2012-05-02"
# 上櫃換了好幾次查詢頁：從哪天起用哪個網址
OTC_PAGES = {
    "of": [("2014-12-01", "of"), ("2007-04-21", "of_his"), ("2007-01-01", "of_2007"), ("2004-06-01", "of_2004")],
    "om": [("2007-01-01", "om"), ("2003-08-01", "om_2003")],
}
FINAL_HOUR = {"f": 18, "m": 22}     # 當天這個時間以後查到的才算定案
FIRST_HOUR = 15                     # 當天這個時間以前還不會公布，不必查
RECHECK_HOUR = 8                    # 官方有時當晚或隔天清晨還會修正（多半是投信），隔天這個時間以後再查一次才不再查
LOOKBACK = 10
COLS = "tfidms"

TWSE = "https://www.twse.com.tw/rwd/zh/"
TPEX = "https://www.tpex.org.tw/www/zh-tw/"
HIST = "https://hist.tpex.org.tw/Hist/STOCK/"
K.DELAY.setdefault("hist.tpex.org.tw", 2.0)
URLS = {
    "T86": TWSE + "fund/T86?date={d:%Y%m%d}&selectType=ALLBUT0999&response=json",
    "TWT38U": TWSE + "fund/TWT38U?date={d:%Y%m%d}&response=json",
    "TWT44U": TWSE + "fund/TWT44U?date={d:%Y%m%d}&response=json",
    "TWT43U": TWSE + "fund/TWT43U?date={d:%Y%m%d}&response=json",
    "lm": TWSE + "marginTrading/MI_MARGN?date={d:%Y%m%d}&selectType=ALL&response=json",
    "of": TPEX + "insti/dailyTrade?type=Daily&sect=EW&date={d:%Y/%m/%d}&response=json",
    "om": TPEX + "margin/balance?date={d:%Y/%m/%d}&response=json",
    "of_his": TPEX + "insti/dailyTradeHis?type=Daily&cate=EW&date={d:%Y/%m/%d}&response=json",
    "of_2007": HIST + "3INSTI/DAILY_TRADE/BIGD_{roc}S_N.html",
    "of_2004": HIST + "3INSTI/DAILY_TRADE/BIGD{roc}S_N.html",
    "om_2003": HIST + "MARGIN_TRADING/MARGIN_BALANCE/RSTA3106_{roc}.html",
}


# ---------------------------------------------------------------- 解析

def _int(v) -> int:
    x = num(v)
    if x is None:
        raise K.Unexpected(f"不是數字：{v!r}")
    return round(x)


def _table(text: str, day: date, want: str) -> tuple[list[str], list] | None:
    """回傳欄名含 want 的那張表（欄名, 列）；休市或官方沒有那天的資料回 None。"""
    d = K._json(text)
    stat = d.get("stat")
    if str(stat).lower() != "ok":
        if "沒有符合" in str(stat):
            return None
        raise K.Unexpected(f"{day}：{str(stat)[:120]}")
    if d.get("date") != f"{day:%Y%m%d}":
        raise K.Unexpected(f"日期不符：要 {day}，回 {d.get('date')}")
    tables = [([re.sub(r"\s", "", str(f)) for f in t.get("fields") or []], t["data"])
              for t in d.get("tables") or [d] if t.get("data")]
    hit = [t for t in tables if want in t[0]]
    if not hit:
        if tables and want == "代號":
            raise K.Unexpected(f"{day}：找不到「{want}」欄，有 {tables[0][0][:6]}")
        return None
    return hit[-1]


def _rows(data: list, at: int = 0):
    for r in data:
        code = str(r[at]).strip()
        if K.is_stock(code):
            yield code, r


def _checked(day: date, name: str, total: int, bad: list[str]) -> None:
    """官方表自己的加總對不起來：少數幾列記下來，超過一成就是欄位讀錯了。"""
    if bad:
        log(f"  {name} {day}：{len(bad)}/{total} 列加總不符，例 {bad[0]}")
    if len(bad) > max(3, total * 0.1):
        raise K.Unexpected(f"{name} {day}：{len(bad)}/{total} 列加總不符，欄位可能變了")


def parse_t86(text: str, day: date) -> dict | None:
    """上市三大法人買賣超日報 → {代號: [外資, 投信, 自營商]}（股）。"""
    got = _table(text, day, "證券代號")
    if not got:
        return None
    names, data = got
    f = next(i for i, n in enumerate(names) if n in ("外陸資買賣超股數(不含外資自營商)", "外資買賣超股數"))
    i, d, s = (names.index(n) for n in ("投信買賣超股數", "自營商買賣超股數", "三大法人買賣超股數"))
    return _flows(day, "上市法人", data, (f, i, d, s))


def parse_otc_flow(text: str, day: date) -> dict | None:
    """上櫃三大法人買賣明細資訊；2018-01-15 起欄名改成每組都叫買進、賣出、買賣超，靠位置分。"""
    got = _table(text, day, "代號")
    if not got:
        return None
    names, data = got
    if names[-1] == "三大法人買賣超股數合計" and len(names) == 24 and all(names[i] == "買賣超股數" for i in range(4, 23, 3)):
        at = (4, 13, 22, 23)
    else:
        dealer = "自營淨買股數" if "自營淨買股數" in names else "自營商淨買股數"
        at = tuple(names.index(n) for n in ("外資及陸資淨買股數", "投信淨買股數", dealer, "三大法人買賣超股數"))
    return _flows(day, "上櫃法人", data, at)


def page_rows(text: str) -> list[list[str]]:
    """櫃買歷史網頁檔的表格 → 每列非空白的儲存格文字。"""
    out = []
    text = re.sub(r"(?is)<script\b.*?(</script\s*>|\Z)", "", text)      # 站台會在檔尾塞一段程式碼，黏在最後一格
    for tr in re.split(r"(?i)<tr\b", text)[1:]:
        cells = [html.unescape(re.sub(r"<[^>]*>", "", td.partition(">")[2])).replace("\xa0", " ").strip()
                 for td in re.split(r"(?i)<td\b", tr)[1:]]
        out.append([c for c in cells if c])
    return out


def _page(text: str, day: date, name: str) -> list[list[str]] | None:
    """先確認是那一天的檔案；沒有這個檔案（站台回查無資料的頁面）回 None。"""
    roc = f"{day.year - 1911}{day:%m%d}"
    said = f"{day.year - 1911}年{day:%m}月{day:%d}日"
    if roc not in text and said not in text:
        if len(text) < 6000:
            return None
        raise K.Unexpected(f"{name} {day}：網頁檔裡找不到日期")
    return page_rows(text)


def parse_otc_flow_page(text: str, day: date) -> dict | None:
    rows = _page(text, day, "上櫃法人")
    if rows is None:
        return None
    # 早年的網頁檔中文會變亂碼，不能靠欄名：每一列都要符合「買－賣＝淨買」三組，再加上三者相加等於合計
    data = [r for r in rows if len(r) == 12 and K.is_stock(r[0])]
    if not data:
        raise K.Unexpected(f"上櫃法人 {day}：網頁檔裡讀不到個股")
    bad = [r[0] for r in data if any(_int(r[i]) - _int(r[i + 1]) != _int(r[i + 2]) for i in (2, 5, 8))]
    _checked(day, "上櫃法人買賣", len(data), bad)
    return _flows(day, "上櫃法人", data, (4, 7, 10, 11))


def parse_otc_margin_page(text: str, day: date) -> dict | None:
    """欄位：代號 名稱｜前日 買 賣 償還 今日 (屬證金) 限額｜前日 賣 買 償還 今日 (屬證金) …；靠加總核對欄位沒讀錯。"""
    rows = _page(text, day, "上櫃融資融券")
    if rows is None:
        return None
    data = [r for r in rows if len(r) >= 13 and K.is_stock(r[0])]
    if not data:
        raise K.Unexpected(f"上櫃融資融券 {day}：網頁檔裡讀不到個股")
    short = 8 if len(data[0]) == 13 else 9      # 2004 年以前沒有「屬證金」欄
    return _balances(day, "上櫃融資融券", data, (2, 3, 4, 5, 6), tuple(range(short, short + 5)))


def _flows(day: date, name: str, data: list, at: tuple) -> dict:
    out, bad = {}, []
    for code, r in _rows(data):
        f, i, d, s = (_int(r[x]) for x in at)
        if f + i + d != s:
            bad.append(f"{code} {f}+{i}+{d}≠{s}")
        out[code] = [f, i, d]
    _checked(day, name, len(out), bad)
    return out


def parse_one(text: str, day: date) -> dict | None:
    """上市外資、投信、自營商各自的買賣超彙總表 → {代號: 股}；第一個「買賣超股數」就是要的那欄。"""
    got = _table(text, day, "證券代號")
    if not got:
        return None
    names, data = got
    v = names.index("買賣超股數")
    return {code: _int(r[v]) for code, r in _rows(data, names.index("證券代號"))}


def parse_listed_margin(text: str, day: date) -> dict | None:
    """上市融資融券彙總 → {代號: [融資餘額, 融券餘額]}（張）。"""
    got = _table(text, day, "代號")
    if not got:
        return None
    names, data = got
    m, s = (i for i, n in enumerate(names) if n == "今日餘額")
    if names[m - 4:m] != ["買進", "賣出", "現金償還", "前日餘額"] or names[s - 4:s] != ["買進", "賣出", "現券償還", "前日餘額"]:
        raise K.Unexpected(f"上市融資融券欄位不符：{names}")
    # 融資：前日＋買進－賣出－償還；融券：前日＋賣出－買進－償還
    return _balances(day, "上市融資融券", data, (m - 1, m - 4, m - 3, m - 2, m), (s - 1, s - 3, s - 4, s - 2, s))


def parse_otc_margin(text: str, day: date) -> dict | None:
    got = _table(text, day, "代號")
    if not got:
        return None
    names, data = got
    at = [tuple(names.index(n) for n in group) for group in
          (("前資餘額(張)", "資買", "資賣", "現償", "資餘額"), ("前券餘額(張)", "券賣", "券買", "券償", "券餘額"))]
    return _balances(day, "上櫃融資融券", data, *at)


def _balances(day: date, name: str, data: list, long: tuple, short: tuple) -> dict:
    out, bad = {}, []
    for code, r in _rows(data):
        row = []
        for at in (long, short):
            before, plus, minus, paid, now = (_int(r[x]) for x in at)
            if before + plus - minus - paid != now:
                bad.append(f"{code} {before}+{plus}-{minus}-{paid}≠{now}")
            row.append(now)
        out[code] = row
    _checked(day, name, len(out), bad)
    return out


def fetch_day(c: K.Client, key: str, d: date) -> dict | None:
    """key 是市場加種類（lf、lm、of、om）；那天官方沒有資料回 None。"""
    get = lambda url, parse: c.get(URLS[url].format(d=d, roc=f"{d.year - 1911}{d:%m%d}"), lambda t: parse(t, d))  # noqa: E731
    if key == "lm":
        return get("lm", parse_listed_margin)
    if key in OTC_PAGES:
        page = next(p for since, p in OTC_PAGES[key] if d.isoformat() >= since)
        return get(page, {"of": parse_otc_flow, "of_his": parse_otc_flow, "om": parse_otc_margin,
                          "of_2007": parse_otc_flow_page, "of_2004": parse_otc_flow_page, "om_2003": parse_otc_margin_page}[page])
    if d.isoformat() >= T86_FROM:
        return get("T86", parse_t86)
    parts = [get(u, parse_one) for u in ("TWT38U", "TWT44U", "TWT43U")]
    if not any(parts):
        return None
    if not parts[0]:
        raise K.Unexpected(f"上市法人 {d}：三張表只有部分有資料")
    parts = [p or {} for p in parts]
    return {code: [p.get(code, 0) for p in parts] for code in sorted(set().union(*parts))}


# ---------------------------------------------------------------- 壓縮字串

def pack(values: list) -> str:
    """[12, -3, 0, 0, None] → "+12-3z2x"：帶正負號的數、z 是連續幾個 0、x 是連續幾個空值。"""
    out, i = [], 0
    while i < len(values):
        v = values[i]
        if v:
            out.append(f"{v:+d}")
            i += 1
            continue
        n = 1
        while i + n < len(values) and values[i + n] == v and (values[i + n] is None) == (v is None):
            n += 1
        out.append(("x" if v is None else "z") + (str(n) if n > 1 else ""))
        i += n
    return "".join(out)


def unpack(text: str) -> list:
    out: list = []
    for kind, run, n in re.findall(r"([zx])(\d*)|([+-]\d+)", text):
        out += [int(n)] if n else [0 if kind == "z" else None] * int(run or 1)
    return out


def lots(shares: int) -> int:
    """股 → 張，四捨五入（0.5 往外進）。"""
    n = (abs(shares) + 500) // 1000
    return n if shares >= 0 else -n


Rows = dict[str, list]      # {日期: [外資, 投信, 自營商, 融資餘額, 融券餘額]}，單位張
EPOCH = date(1970, 1, 1)


def encode(rows: Rows) -> dict[str, str]:
    gaps, prev = [], None
    cols: list[list] = [[], [], [], [], []]
    last = [0, 0]
    for iso in sorted(rows):
        d = date.fromisoformat(iso)
        gaps.append((d - EPOCH).days if prev is None else (d - prev).days - (3 if prev.weekday() == 4 else 1))
        prev = d
        f, i, x, m, s = rows[iso]
        for k, v in enumerate((f, i, x)):
            cols[k].append(v)
        for k, v in enumerate((m, s)):
            cols[3 + k].append(None if v is None else v - last[k])
            if v is not None:
                last[k] = v
    return dict(zip(COLS, map(pack, [gaps, *cols])))


def decode(doc: dict[str, str]) -> Rows:
    gaps, f, i, x, m, s = (unpack(doc[k]) for k in COLS)
    out: Rows = {}
    d, last = EPOCH, [0, 0]
    for n, gap in enumerate(gaps):
        d += timedelta(days=gap + (0 if n == 0 else 3 if d.weekday() == 4 else 1))
        row = [f[n], i[n], x[n]]
        for k, col in enumerate((m, s)):
            if col[n] is not None:
                last[k] += col[n]
            row.append(None if col[n] is None else last[k])
        out[d.isoformat()] = row
    return out


# ---------------------------------------------------------------- 檔案

def read_year(year: str, out: Path = OUT) -> dict[str, Rows]:
    data = {}
    for p in sorted((out / "y" / year).glob("??.json")):
        # 壞檔直接報錯：當成空的會讓當年資料被靜默清掉
        for code, doc in json.loads(p.read_text(encoding="utf-8"))["s"].items():
            data[code] = decode(doc)
    return data


def write_year(year: str, data: dict[str, Rows], out: Path = OUT) -> dict[str, str]:
    """回傳 {'年/前兩碼': 內容雜湊}；內容沒變的檔案不改寫。一檔一行，git 只需存差異。"""
    shards: dict[str, list[str]] = {}
    for code in sorted(data):
        if data[code]:
            shards.setdefault(code[:2], []).append(f'"{code}":' + json.dumps(encode(data[code]), separators=(",", ":")))
    ver = {}
    for key, lines in shards.items():
        text = '{"s":{\n' + ",\n".join(lines) + "\n}}\n"
        path = out / "y" / year / f"{key}.json"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        ver[f"{year}/{key}"] = hashlib.sha1(text.encode()).hexdigest()[:8]
    return ver


def write_index(idx: dict, codes: set[str], out: Path = OUT) -> None:
    idx["years"] = sorted({k.split("/")[0] for k in idx["ver"] if "/" in k})
    idx["noBase"] = sorted(codes - {p.stem for p in (out / "d").glob("*.json")})
    write_json(out / "index.json", idx)


def market_days(code: str, kdir: Path = K.OUT) -> dict[str, str]:
    """K 線資料裡這檔每個有成交的日子在哪個市場：{日期: 市場}。"""
    out = {}
    base = read_json(kdir / "d" / f"{code}.json", None)
    if base:
        out = {iso: m for iso, m, _ in K.decode_base(base)}
    for p in sorted((kdir / "y").glob(f"*/{code[:2]}.json")):
        doc = _year_doc(p)
        out |= {doc["dates"][r[0]]: r[1] for r in doc["s"].get(code, [])}
    return out


_docs: dict[Path, dict] = {}


def _year_doc(p: Path) -> dict:
    if p not in _docs:
        _docs[p] = json.loads(p.read_text(encoding="utf-8"))
    return _docs[p]


def trading_days() -> list[str]:
    """交易日：幾檔天天有成交的大型股的 K 線日期聯集（上市與上櫃的交易日相同；上市的 K 線從 2004-02 起，更早靠上櫃的）。"""
    return sorted(set().union(*(market_days(c) for c in ("2330", "2317", "2303", "2002", "5347", "5483", "8069"))))


# ---------------------------------------------------------------- 補歷史

class RawYears:
    """chips_raw/<市場種類>/<年>.json.gz：{日期: {代號: [...]}}；查過但官方沒資料的是 {}。"""

    def __init__(self, key: str):
        self.dir = RAW / key
        self.years: dict[str, dict] = {}
        self.dirty: set[str] = set()

    def year(self, y: str) -> dict:
        if y not in self.years:
            p = self.dir / f"{y}.json.gz"
            self.years[y] = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        return self.years[y]

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for y in sorted(self.dirty):
            blob = json.dumps(dict(sorted(self.years[y].items())), separators=(",", ":"))
            tmp = self.dir / f"{y}.tmp"
            tmp.write_bytes(gzip.compress(blob.encode(), 6))
            tmp.replace(self.dir / f"{y}.json.gz")
        self.dirty.clear()


def cmd_fetch(args) -> int:
    keys = [args.market + k for k in KINDS]
    raw = {k: RawYears(k) for k in keys}
    end = args.end or (now_taipei().date() - timedelta(days=1)).isoformat()
    todo = [(d, k) for d in reversed(trading_days()) if d <= end for k in keys
            if d >= START[k] and d not in raw[k].year(d[:4])]
    todo = todo[:args.limit or None]
    log(f"{K.MARKETS[args.market]}：還有 {len(todo)} 份日報要查")
    deadline = time.monotonic() + args.max_minutes * 60
    c = K.Client()
    fails = n = 0
    done = True
    try:
        for d, k in todo:
            if time.monotonic() > deadline:
                log("時間到，先收工")
                done = False
                break
            try:
                rows = fetch_day(c, k, date.fromisoformat(d))
            except (K.Blocked, K.Unexpected) as exc:
                fails += 1
                done = False
                log(f"  {k} {d} 放棄：{exc}")
                if fails >= 3:
                    log("連續三次失敗，先收工")
                    break
                continue
            fails = 0
            if not rows:
                log(f"  {k} {d}：官方沒有資料")
            raw[k].year(d[:4])[d] = rows or {}
            raw[k].dirty.add(d[:4])
            n += 1
            if n % 200 == 0:
                for r in raw.values():
                    r.save()
                log(f"  到 {d}，本次 {n} 份，{c.requests} 次請求")
    finally:
        for r in raw.values():
            r.save()
        c.close()
    log(f"{'全部查完' if done else '尚未查完'}，共 {c.requests} 次請求")
    return 0


def stock_rows(days: dict[str, str], flow: dict[str, dict], margin: dict[str, dict], covered: dict[str, set]) -> Rows:
    """一檔的全部日子。

    days {日期: 市場}（K 線）；flow、margin {市場: {日期: 數字}}（官方表上有這檔的日子）；
    covered {市場種類: 官方有資料的日期}。官方法人表只列有買賣的個股，所以有官方資料而表上沒有＝0。
    """
    if not days:
        return {}
    first = min(days)
    out: Rows = {}
    seen = {d for m in "lo" for t in (flow[m], margin[m]) for d in t if d >= first}
    for d in sorted(set(days) | seen):
        m = days.get(d) or next((x for x in "lo" if d in flow[x] or d in margin[x]), "")
        if m not in ("l", "o"):
            continue
        f = [lots(v) for v in flow[m].get(d, (0, 0, 0))] if d in covered[m + "f"] else [None] * 3
        b = margin[m].get(d) or [None, None]
        if d in covered[m + "f"] or b[0] is not None:
            out[d] = [*f, *b]
    return out


def _late(first: str, start: str) -> bool:
    """最早的資料離官方起點超過十天，就是還沒補完。"""
    return not first or (date.fromisoformat(first) - date.fromisoformat(start)).days > 10


def cmd_build(args) -> int:
    codes = K.site_codes()
    data = {k: {} for k in START}       # {市場種類: {代號: {日期: 數字}}}
    covered = {k: set() for k in START}
    holes = {k: [] for k in START}
    for k in START:
        for p in sorted((RAW / k).glob("*.json.gz")):
            for d, rows in json.loads(gzip.decompress(p.read_bytes())).items():
                if d < args.since:
                    continue
                if not rows:
                    holes[k].append(d)
                    continue
                covered[k].add(d)
                for code, v in rows.items():
                    if code in codes:
                        data[k].setdefault(code, {})[d] = v
    this_year = str(now_taipei().year)
    years: dict[str, dict[str, Rows]] = {}
    base_dir = OUT / "d"
    base_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1()
    total = 0
    for code in sorted(codes):
        rows = stock_rows(market_days(code), {m: data[m + "f"].get(code, {}) for m in "lo"},
                          {m: data[m + "m"].get(code, {}) for m in "lo"}, covered)
        total += len(rows)
        base = {d: r for d, r in rows.items() if d[:4] < this_year}
        path = base_dir / f"{code}.json"
        if base:
            path.write_text(json.dumps(encode(base), separators=(",", ":")) + "\n", encoding="utf-8")
            digest.update(path.read_bytes())
        else:
            path.unlink(missing_ok=True)
        for d, r in rows.items():
            if d[:4] >= this_year:
                years.setdefault(d[:4], {}).setdefault(code, {})[d] = r
    ver = {"d": digest.hexdigest()[:8]}
    for y, x in years.items():
        ver.update(write_year(y, x))
    last = lambda kind: max((max(covered[m + kind], default="") for m in "lo"))  # noqa: E731
    done = {d: ",".join(k for k in START if d in covered[k]) for d in trading_days()[-LOOKBACK:]}
    write_index({"asOf": {k: last(k) for k in KINDS},
                 "start": {m: {k: min(covered[m + k], default="") for k in KINDS} for m in "lo"},
                 "pending": [k for k in START if _late(min(covered[k], default=""), START[k])],
                 "ver": ver, "done": {d: v for d, v in done.items() if v}}, codes)
    for k in START:
        gaps = [d for d in trading_days() if covered[k] and min(covered[k]) <= d <= max(covered[k]) and d not in covered[k]]
        log(f"{k}：{min(covered[k], default='—')}～{max(covered[k], default='—')} {len(covered[k])} 天，中間缺 {len(gaps)} 天 {gaps[:20]}；官方沒資料 {sorted(holes[k])[:20]}")
    log(f"完成：{len(codes)} 檔、{total} 筆")
    return 0


# ---------------------------------------------------------------- 每日更新

def apply_day(rows: dict[str, Rows], key: str, iso: str, got: dict, markets: dict[str, str]) -> None:
    """把一份日報寫進當年資料。markets 是那天每檔在哪個市場（K 線）。"""
    m, kind = key
    for code in {c for c, x in markets.items() if x == m} | (set(got) & set(rows)):
        if markets.get(code, m) != m:
            continue
        row = rows.setdefault(code, {}).setdefault(iso, [None] * 5)
        if kind == "f":
            row[:3] = [lots(v) for v in got.get(code, (0, 0, 0))]
        else:
            row[3:] = got.get(code) or [None, None]
        if row == [None] * 5:
            del rows[code][iso]


def update_days(idx: dict, data: dict[str, dict[str, Rows]], markets_on, now, fetch) -> int:
    """把還沒定案的日報查一次；回傳有新資料的份數。markets_on(日期) → {代號: 市場}；fetch(市場種類, 日)。"""
    done, changed = idx["done"], 0
    again = idx.setdefault("again", {})     # {日期: 當天抓的、隔天還要再查一次的表}
    today = now.date()
    for back in range(LOOKBACK, -1, -1):
        d = today - timedelta(days=back)
        iso = d.isoformat()
        markets = markets_on(iso)
        if not markets:         # 休市，或 K 線還沒有這天
            continue
        if d == today and now.hour < FIRST_HOUR:
            continue
        for key in START:
            have = set(filter(None, done.get(iso, "").split(",")))
            redo = set(filter(None, again.get(iso, "").split(",")))
            if key in have and (d == today or key not in redo):
                continue
            try:
                got = fetch(key, d)
            except (K.Blocked, K.Unexpected) as exc:
                log(f"  {key} {iso}：{exc}")
                continue
            if not got:
                continue
            apply_day(data.setdefault(iso[:4], {}), key, iso, got, markets)
            changed += 1
            final = d < today or now.hour >= FINAL_HOUR[key[1]]
            log(f"  {K.MARKETS[key[0]]}{KINDS[key[1]]} {iso}：{len(got)} 檔{'' if final else '（尚未定案）'}")
            idx["asOf"][key[1]] = max(idx["asOf"][key[1]], iso)
            if final:
                done[iso] = ",".join(sorted(have | {key}))
                settled = d < today - timedelta(days=1) or (d < today and now.hour >= RECHECK_HOUR)
                again[iso] = ",".join(sorted(redo - {key} if settled else redo | {key}))
    idx["done"] = {k: done[k] for k in sorted(done)[-2 * LOOKBACK:]}
    idx["again"] = {k: again[k] for k in sorted(again) if again[k] and k >= (today - timedelta(days=LOOKBACK)).isoformat()}
    return changed


def cmd_daily(args) -> int:
    idx = read_json(OUT / "index.json", None)
    if not idx:
        log("還沒有法人與融資融券的歷史資料，先跑 chips.py fetch 與 build")
        return 0
    now = now_taipei()
    touched = {str((now.date() - timedelta(days=i)).year) for i in (0, LOOKBACK)}
    data = {y: read_year(y) for y in touched}
    prices = {y: K.read_year(y) for y in touched}
    markets_on = lambda iso: {c: x[iso][0] for c, x in prices.get(iso[:4], {}).items() if iso in x}  # noqa: E731
    c = K.Client(tries=2, backoff=8)
    try:
        changed = update_days(idx, data, markets_on, now, lambda key, d: fetch_day(c, key, d))
    finally:
        c.close()
    for y, x in data.items():
        idx["ver"].update(write_year(y, x))
    write_index(idx, K.site_codes())
    log(f"法人到 {idx['asOf']['f']}、融資融券到 {idx['asOf']['m']}，本次更新 {changed} 份，{c.requests} 次請求")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--market", choices=("l", "o"), required=True)
    f.add_argument("--end", default="", help="只查這天以前（預設昨天）")
    f.add_argument("--max-minutes", type=float, default=330)
    f.add_argument("--limit", type=int, default=0, help="最多查幾份（試跑用）")
    f.set_defaults(run=cmd_fetch)
    b = sub.add_parser("build")
    b.add_argument("--since", default="", help="只整理這天以後（分批上線用，預設全部）")
    b.set_defaults(run=cmd_build)
    sub.add_parser("daily").set_defaults(run=cmd_daily)
    args = ap.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
