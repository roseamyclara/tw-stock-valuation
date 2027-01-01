"""從財報 PDF 的文字讀「合約負債」附註表：一份財報通常同時列本期、去年底、去年同期。

只認「期末餘額」的表格列：上方要有日期欄，欄數要和金額數相同。
現金流量表的增減、期初認列為收入的金額、保險合約負債、敘述文字裡的數字都不採用。
同一份財報裡不同位置的數字不一致時不猜，留空並記下來。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

CN = {"○": 0, "〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_N = "[0-9○〇零一二三四五六七八九十]"
_FULL = re.compile(rf"({_N}{{3,4}})年({_N}{{1,2}})月({_N}{{1,3}})日")
_DOTTED = re.compile(r"(?<![\d,./])(\d{3,4})\s?[./]\s?(\d{1,2})\s?[./]\s?(\d{1,2})(?![\d,./])")
_YEAR = re.compile(rf"({_N}{{3,4}})\s*年(?!\s*度)")
_MD = re.compile(rf"({_N}{{1,2}})\s*月\s*({_N}{{1,3}})\s*日")
_AMOUNT = re.compile(r"\(\s*\d[\d,]*\s*\)|\d[\d,]*|(?<![^\s$])[-－—–─]{1,2}(?![^\s$])")
_CHANGE = re.compile(r"增加|減少|變動|期初|認列|轉列|收入|本期|至|影響|利息")
UNIT = re.compile(r"(?:單位:|均以|係以?|除.{0,12}外,?為?)[^。；0-9]{0,24}?(百萬元|仟元|千元|[台臺]幣元)")
QUARTER_ENDS = {"03-31", "06-30", "09-30", "12-31"}
FACTOR = {"百萬元": 1_000_000, "仟元": 1_000, "千元": 1_000}


def tidy(text: Any) -> str:
    """PDF 常用「相容漢字」（看起來一樣、編碼不同的 年、流、不…），先換回一般字。"""
    return re.sub(r"[\u2e80-\u2fdf\uf900-\ufaff]", lambda m: unicodedata.normalize("NFKC", m[0]), str(text or ""))


_OTHER_KINDS = re.compile("(?:再?保險|保證|外匯|換匯|選擇權|租賃)合約負債|合約負債準備")


def mentions(text: Any) -> bool:
    """有沒有提到客戶合約的合約負債；保險合約負債、財務保證合約負債是別的科目。"""
    return "合約負債" in _OTHER_KINDS.sub("", squeeze(text))


def about_balance(page: str) -> bool:
    """這一頁有合約負債的表格、標題或餘額敘述，不只是會計政策裡的一句話。"""
    lines = [_OTHER_KINDS.sub("", squeeze(line)) for line in str(page).split("\n")]
    return not no_balance(page) and any(
        re.match(r"(?:\(?[一二三四五六七八九十0-9A-Za-z]{1,4}[).、])*(?:合約資產(?:及|與|和))?合約負債(?!之變動|係|於|主要|。|\([\d,]+\)$)", line) or
        re.search(r"之合約負債|合約負債(?!期初)[^。]{0,12}(?:如下|餘額|金額)|無[^。]{0,20}合約負債", line) for line in lines)


def squeeze(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).replace("（", "(").replace("）", ")").replace("：", ":").replace("﹝", "(").replace("﹞", ")")


def cn_int(text: str) -> int:
    if text.isdigit():
        return int(text)
    if "十" in text:
        a, b = text.split("十", 1)
        return (CN[a] if a else 1) * 10 + (CN[b] if b else 0)
    return int("".join(str(CN[c]) if c in CN else c for c in text))


def iso(year: str, month: str, day: str) -> str | None:
    try:
        y, m, d = cn_int(year), cn_int(month), cn_int(day)
    except (KeyError, ValueError):
        return None
    y = y + 1911 if y < 1000 else y
    if (m, d) == (1, 1):            # 1 月 1 日的期初餘額就是前一年底的餘額
        y, m, d = y - 1, 12, 31
    return f"{y:04d}-{m:02d}-{d:02d}" if 1990 < y < 2100 and 1 <= m <= 12 and 1 <= d <= 31 else None


def header_dates(line: str, following: str = "") -> tuple[list[str] | None, int]:
    """這一行（或和下一行合起來）是日期欄標題時，回傳 (日期, 用掉幾行)；期間（1月1日至…）回傳空清單。"""
    z = squeeze(line).replace("民國", "").replace("中華", "")
    if len(z) > 120 or re.search(r"[。，、;；]", z):
        return None, 0
    full, rest = _FULL.findall(z), _FULL.sub("", z)
    if not full:
        full, rest = _DOTTED.findall(line), squeeze(_DOTTED.sub("", line))
    if full:
        if len(rest) > 30:
            return None, 0
        if re.search("[至~～]|年度", z):
            return [], 1
        return [d for d in (iso(*f) for f in full) if d], 1
    years = _YEAR.findall(z)
    if years and len(_YEAR.sub("", z)) <= 12:
        nxt = squeeze(following)
        if "至" in nxt:
            return [], 2
        days = _MD.findall(nxt)
        if len(days) == len(years) and len(_MD.sub("", nxt)) <= 6:
            return [d for d in (iso(y, *md) for y, md in zip(years, days)) if d], 2
    if re.search(r"(月1日|月一日)至|年度|第[一二三四1-4]季", z) and len(z) < 60:
        return [], 1
    return None, 0


def split_row(line: str) -> tuple[str, list[str]]:
    """把一列拆成 (標題, 金額)；標題裡的附註編號不算金額。"""
    text = line.replace("＄", "$").replace("，", ",").strip()
    text = re.sub(r"^\d{2}[0-9xX]{2}\s+(?=[\u4e00-\u9fff])", "", text)      # 主表每列前面的科目代號
    text = re.sub(r"\(\s*(?=\d[\d,]*\s*\))", "(", text)
    m = re.search(r"\$|\s{2,}(?=\(?\d|[-－—–─]{1,2}(?:\s|$))|\s(?=\(?\d{1,3}(?:,\d{3})+)", text)
    if re.match(r"^(\$|\(?\d[\d,]*\)?(\s|$)|[-－—–─]{1,2}(\s|$))", text):
        label, rest = "", text
    elif m:
        label, rest = text[: m.start()], text[m.start():]
    else:
        return text, []
    rest = rest.replace("$", " ")
    if re.search(r"[\u4e00-\u9fff]", rest):      # 金額區夾文字：不是單純的金額列
        rest = re.split(r"[\u4e00-\u9fff]", rest)[0]
    return label, _AMOUNT.findall(rest)


def to_number(raw: str) -> int | None:
    """「-」是沒有餘額或沒有揭露，分不出來，一律當作沒有數字，不改寫成 0。"""
    s = re.sub(r"[\s,]", "", raw)
    if re.fullmatch(r"[-－—–─]{1,2}", s):
        return None
    return -int(s.strip("()")) if s.startswith("(") else int(s)


def liquidity(label: str, context: str = "") -> str | None:
    for text in (squeeze(label), squeeze(context)):
        if re.search("流動(?:及|與|和|、)非流動", text):
            return None
        if "非流動" in text:
            return "noncurrent"
        if "流動" in text:
            return "current"
    return None


def clean_label(label: str) -> str:
    z = squeeze(label)
    z = re.sub(r"^(?:\d{4}[A-Z]?\d?|[(（]?[一二三四五六七八九十0-9A-Za-z]{1,3}[)）.、])", "", z)
    return re.sub(r"\((?:附註|註|請?詳)[^()]*(?:\([^()]*\))?[^()]*\)", "", z)


def add(a: int | None, b: int | None) -> int | None:
    return None if a is None and b is None else (a or 0) + (b or 0)


def fit(amounts: list[str], n: int) -> list[int | None] | None:
    if n and len(amounts) == n:
        return [to_number(a) for a in amounts]
    if n and len(amounts) == 2 * n and all(abs(to_number(a) or 0) <= 100 for a in amounts[1::2]):   # 金額＋百分比
        return [to_number(a) for a in amounts[::2]]
    return None


def unit_factor(pages: Iterable[str]) -> int:
    """整份財報的金額單位：每頁第一個「單位」投票，不被附註裡提到的百萬元帶走。"""
    votes: dict[int, int] = {}
    for page in pages:
        m = UNIT.search(squeeze(page))
        if m:
            k = FACTOR.get(m[1], 1)
            votes[k] = votes.get(k, 0) + 1
    if not votes:
        raise ValueError("財報 PDF 找不到明確的金額單位")
    return max(votes, key=votes.get)


_PAGE_NO = re.compile(r"^[-－–—~～]\d{1,3}[-－–—~～]$")


_FIGURE = re.compile(r"(?<![\d,])\d{1,3}(?:,\d{3})+")


def is_face(page: str) -> bool:
    """資產負債表主表那一頁"""
    return "資產負債表" in squeeze(page)[:200]


def unit_mismatch(pages: Iterable[str]) -> bool:
    """主表用仟元、附註卻用元（高興昌 2026Q3 就是）：附註頁的數字比主表最大的還大十倍以上，單位不能照套。"""
    biggest = lambda group: max((int(x.replace(",", "")) for page in group for x in _FIGURE.findall(page)), default=0)
    pages = list(pages)
    face = biggest(p for p in pages if is_face(p) and "流動負債" in squeeze(p))
    return bool(face) and biggest(p for p in pages if about_balance(p) and not is_face(p)) > 10 * face


def same_group(line: str) -> bool:
    """金額前沒有「$」＝和上一列同一組、還有下文；有「$」＝新的一組，或這一組的合計。"""
    return "$" not in line.replace("＄", "$")


def total_of(rows: list[list[int | None]]) -> list[int | None]:
    out = rows[0]
    for row in rows[1:]:
        out = [add(a, b) for a, b in zip(out, row)]
    return out


_RELATED = re.compile("關係人(?:類別|名稱)")
# 「本集團認列客戶合約收入相關之合約負債（帳列其他流動負債）如下：」下面只有一列「合計」
_INTRO = re.compile(r"相關之合約負債(\([^()]*\))?如下:?$")


def candidates(page: str) -> list[dict[str, Any]]:
    """一頁裡每一個合約負債餘額：{dates, values, kind, label}；values 是 None 表示有這一列但讀不出來"""
    raw = [line.rstrip() for line in page.split("\n") if line.strip() and not _PAGE_NO.match(squeeze(line))]
    dates: list[str] = []
    partial = False             # 這張表是關係人交易（表頭有關係人名稱欄），只列出一部分
    heading = section = ""      # section：同一個附註裡單獨一行的「流動」「非流動」小標
    out: list[dict[str, Any]] = []

    def dates_at(i: int) -> tuple[list[str] | None, int]:
        """第 i 行起是不是日期欄；日期可能一行一個"""
        found, used = header_dates(raw[i], raw[i + 1] if i + 1 < len(raw) else "")
        j = i + used
        while found and len(found) < 4 and j < len(raw) and len(squeeze(raw[j])) <= 24:
            more, u = header_dates(raw[j], raw[j + 1] if j + 1 < len(raw) else "")
            if not more:
                break
            found, j = found + more, j + u
        return found, j - i

    def emit(values, kind=None, label="", why="") -> None:
        out.append({"dates": dates, "values": values, "kind": kind, "label": label, "heading": section or heading, "why": why})

    def block(i: int, first: list[tuple[str, list[int | None]]], label: str) -> int:
        """從第 i 行往下讀同一組的細項與合計；回傳讀到哪一行"""
        nonlocal dates
        rows, pending, j, total, unknown = list(first), "", i, None, False
        while j < len(raw) and j < i + 16:
            found, used = dates_at(j)
            if found is not None:
                if rows:
                    break
                dates, j = found if len(set(found)) == len(found) else [], j + used
                continue
            text, amounts = split_row(raw[j])
            if rows and re.match(r"\s*(?:[(（][一二三四五六七八九十\d]+[)）]|\d{1,2}\.\D)", raw[j]):
                break                   # 下一個附註標題
            z = clean_label(text).rstrip(":")
            values = fit(amounts, len(dates))
            if values is None:
                # 細項名稱折行就接下一行；敘述文字或別的表就停
                if amounts or len(z) > 24 or "。" in z or (rows and not re.search(r"[(（]", z) and len(z) > 14):
                    unknown = bool(amounts) and len(z) <= 24 and same_group(raw[j]) and bool(rows)
                    break
                pending, j = pending + z, j + 1
                continue
            z, pending = pending + z, ""
            if rows and (re.match(r"^(合計|總計|小計|淨額)", z) or not z):
                total, j = values, j + 1
                break
            if rows and not same_group(raw[j]):
                break               # 新的一組：前面那組沒有合計列
            if not rows and re.match(r"^(合約資產|應收|退款負債|減:|存貨|負債準備)", z):
                break
            rows.append((z, values))
            j += 1
        if not rows:
            return max(j, i)
        if any(re.search("關係人|母公司|關聯企業", z) for z, _ in rows):
            return j                    # 關係人交易表，只是其中一部分
        summed = total_of([v for _, v in rows])
        if total is not None and total != summed or total is None and (unknown or len(rows) > 1 and not first):
            emit(None, label=label, why="細項加總對不上" if total is not None else "看不出這一組到哪裡為止")
            return j
        by: dict[str | None, list[list[int | None]]] = {}
        for z, v in rows:
            by.setdefault(liquidity(z), []).append(v)
        if None not in by:
            for kind, group in by.items():
                emit(total_of(group), kind, label)
            return j
        # 合計下面常再拆成流動、非流動
        split: dict[str, list[int | None]] = {}
        k = j
        while total is not None and k < len(raw) and k < j + 3:
            text, amounts = split_row(raw[k])
            z, v = clean_label(text), fit(amounts, len(dates))
            if v is None or z not in ("流動", "非流動"):
                break
            split["current" if z == "流動" else "noncurrent"] = v
            k += 1
        if split and total_of(list(split.values())) == summed:
            for kind, v in split.items():
                emit(v, kind, label)
            return k
        emit(summed, liquidity(label), label)
        return j

    i = 0
    while i < len(raw):
        found, used = dates_at(i)
        if found is not None:
            dates = found if len(set(found)) == len(found) else []
            partial = bool(_RELATED.search(squeeze("".join(raw[max(0, i - 2): i + used]))))
            i += used
            continue
        line = raw[i]
        label, amounts = split_row(line)
        z = clean_label(label).rstrip(":")
        if re.match(r"\s*(?:[(（]?[一二三四五六七八九十]+[)）、]|\d{1,2}\.)", line):
            section, heading, partial = "", "", False
        if not amounts and z in ("流動", "非流動"):
            section = z
        if not amounts and len(z) < 40 and "。" not in z and re.search(r"其他(?:非)?流動負債|其他負債|客戶合約|合約餘額|合約負債$", z):
            heading = z
        intro = None if amounts or partial else _INTRO.search(z)
        if intro and i + 1 < len(raw):
            found, used = dates_at(i + 1)
            at = i + 1 + used
            only, more = split_row(raw[at]) if found and at < len(raw) else ("", [])
            if squeeze(only) == "合計" and fit(more, len(found)) and len(set(found)) == len(found):
                dates = found
                emit(fit(more, len(found)), liquidity(intro[1] or ""), "合約負債" + (intro[1] or ""))
                i = at + 1
                continue
        around = squeeze("".join(raw[max(0, i - 2): i + 3]))
        if not z.startswith("合約負債") or len(z) > 60 or "。" in z or _CHANGE.search(re.sub(r"\([^()]*\)", "", z)) \
                or partial or re.search("關係人類別|關係人名稱|關聯企業", around):      # 關係人交易表只列出其中一部分
            i += 1
            continue
        # 標題折行：括號沒關上就接下一行
        step = 1
        while z.count("(") > z.count(")") and step < 3 and i + step < len(raw):
            text, more = split_row(raw[i + step])
            z, amounts, step = clean_label(z + squeeze(text)).rstrip(":"), amounts or more, step + 1
        i += step
        if not amounts:
            i = max(i, block(i, [], z))
            continue
        values = fit(amounts, len(dates))
        if values is None:
            emit(None, liquidity(z), z, f"{len(amounts)} 個金額、{len(dates)} 個日期")
            continue
        # 「合約負債－工程款」「合約負債－銷貨」分列好幾行：要全部加起來才是合約負債
        item = re.sub(r"\([^()]*\)", "", z)[4:].strip("-－—–─")
        nxt = split_row(raw[i]) if i < len(raw) else ("", [])
        if item and liquidity(z) is None and clean_label(nxt[0]).startswith("合約負債") and fit(nxt[1], len(dates)):
            i = block(i, [(z, values)], "合約負債")
            continue
        emit(values, liquidity(z), z)
    return out


_LOOSE = re.compile(rf"(?:({_N}{{3,4}})年)?({_N}{{1,2}})月({_N}{{1,3}})日")
_MONEY = re.compile(r"(\$?)(\d[\d,]*)(百萬元|仟元|千元|元)?")
_NONE = re.compile(r"(?:並?無|沒有|未有)[^。,，;；]{0,24}合約負債|合約負債:?(?:無此情形|無。|不適用|(?:餘額)?為\$?0(?![\d,.]))")


def narrative(page: str, factor: int) -> list[dict[str, Any]]:
    """敘述句：「…年九月三十日、…及九月三十日止，…合約負債餘額分別為33,081千元、5,207千元及4,464千元」（元）"""
    out = []
    for sentence in squeeze(page).split("。"):
        at = sentence.rfind("合約負債")
        if at < 0 or not mentions(sentence):
            continue
        begin = max([m.start() for m in re.finditer(rf"截至|於(?=民國|{_N}{{3}}年)", sentence[:at])], default=0)
        tail = sentence[at:]
        near = sentence[begin or max(0, at - 60):]
        if "關係人" in near or not re.search(r"餘額|金額|合約負債(?:\([^()]*\))?(?:分別)?[為計]", near):
            continue
        if re.search("期初|認列|轉列|增加|減少|變動", tail):
            continue
        dates, year = [], None
        for y, m, d in _LOOSE.findall(sentence[begin:at]):
            year = y or year
            if year:
                dates.append(iso(year, m, d))
        money = [int(a.replace(",", "")) * (FACTOR.get(u, 1) if u else factor) for d, a, u in _MONEY.findall(tail) if d or u]
        if dates and None not in dates and len(dates) == len(money) == len(set(dates)):
            out.append({"dates": dates, "values": money, "kind": liquidity("", tail), "whole": tail.startswith("合約負債(")})
    return out


_WHERE = re.compile(r"合約負債[^。]{0,40}?(?:帳列|表列|列於|列報於|包含於|包括於|列為|分類為|係列)[^。]{0,12}?(非流動|流動)")


def no_balance(page: str) -> bool:
    """這一頁就算提到合約負債，也不是全公司的期末餘額：現金流量表的增減、母子公司間交易附表。"""
    return bool(re.search("現金流量表|營業活動之現金流量|營運產生之現金|交易往來對象", squeeze(page)))


def read_contract(pages: list[str], factor: int | None = None) -> dict[str, Any]:
    """回傳 {"dates": {日期: {"current","noncurrent","total"}}, "conflicts", "bad", "none", "nil"}（元）；none＝公司寫明沒有，nil＝表上寫「-」"""
    pages = [tidy(p) for p in pages]
    factor = factor or unit_factor(pages)
    seen: dict[str, dict[str, set[int]]] = {}      # 日期 → 流動／非流動／總額 → 讀到的金額（元）
    bad: list[Any] = []
    nil: set[str] = set()           # 表上寫「-」的日期
    whole = squeeze("".join(pages))
    where = {m[1] for m in _WHERE.finditer(whole) if mentions(m[0])}
    face: dict[str, set[str]] = {}      # 日期 → 資產負債表主表自己列出一行的類別
    for page in pages:
        if no_balance(page):
            continue
        for c in candidates(page):
            if is_face(page) and c["values"] and c["kind"]:
                for d, v in zip(c["dates"], c["values"]):
                    if v:
                        face.setdefault(d, set()).add(c["kind"])
            if c["values"] is None:
                bad.append(c)
                continue
            kind = c["kind"] or liquidity("", c["heading"])
            # 「合約負債（帳列其他流動負債）」整筆都在那一類，同時也是總額
            kinds = {kind or "total"} | ({"total"} if c["label"].startswith("合約負債(") else set())
            for d, v in zip(c["dates"], c["values"]):
                if v is None:
                    nil.add(d)
                if v is None or v < 0 or d[5:] not in QUARTER_ENDS:
                    continue
                for name in kinds:
                    seen.setdefault(d, {}).setdefault(name, set()).add(v * factor)
        for c in narrative(page, factor):
            for d, v in zip(c["dates"], c["values"]):
                for kind in {c["kind"] or "total"} | ({"total"} if c["whole"] else set()) if d[5:] in QUARTER_ENDS else ():
                    seen.setdefault(d, {}).setdefault(kind, set()).add(v)
    out: dict[str, dict[str, int | None]] = {}
    conflicts = []
    for d, kinds in seen.items():
        one = {k: next(iter(v)) if len(v) == 1 else None for k, v in kinds.items()}
        cur, non, tot = one.get("current"), one.get("noncurrent"), one.get("total")
        amb = [k for k, v in kinds.items() if len(v) > 1]
        if amb or (None not in (cur, non, tot) and cur + non != tot and tot not in (cur, non)) or \
                (tot is not None and non is None and cur is not None and cur != tot):
            conflicts.append([d, {k: sorted(v) for k, v in kinds.items()}])
            continue
        if tot is not None and cur is None and non is None and len(where) == 1:
            cur, non = (tot, None) if where == {"流動"} else (None, tot)
        if tot is None:
            tot = cur + non if None not in (cur, non) else None
        if tot is None and cur is None and "合約餘額" in whole and not re.search(r"合約負債[^。非]{0,6}流動", whole):
            tot = non                   # 合約餘額表只有非流動這一列：全部就是它
        out[d] = {"current": cur, "noncurrent": non, "total": tot}
    stated_none = bool(_NONE.search(whole)) and not out and not conflicts
    return {"dates": out, "conflicts": conflicts, "bad": bad, "factor": factor, "face": {d: sorted(k) for d, k in face.items()}, "none": stated_none, "nil": sorted(nil - set(out))}
