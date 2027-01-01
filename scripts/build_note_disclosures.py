"""Supplement operating indicators with iXBRL note disclosures.

Why this exists:
- Some issuers (for example TSMC) do not present contract liabilities as a
  separate line on the face of the balance sheet.
- The amount is instead disclosed in the notes and tagged in the filed iXBRL.
- Customer temporary receipts / customer advances are economically useful lead
  indicators but are NOT contract liabilities, so they are stored separately.

This script downloads the official MOPS iXBRL filing, reads facts whose context
instant matches the requested quarter-end date, and classifies note rows by
their visible disclosure labels. Missing values remain null.

It is intentionally resumable: rows store notesChecked/notesCheckedAt so a
bounded number of filings can be processed on each scheduled run without
hammering MOPS.
"""
from __future__ import annotations

import argparse
import io
import re
import time
import zipfile
from datetime import date
from typing import Any

import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

from build_operating_leads import (
    DATA_DIR,
    LATEST_OUT,
    build_latest,
    latest_completed_period,
    load_docs,
    now_taipei,
    period_key,
    periods_for,
    previous_quarter,
    previous_year,
    read_json,
    save_docs,
    write_json,
)
from contract_notes import about_balance, mentions, read_contract, squeeze, tidy, unit_factor, unit_mismatch
from contract_review import review_docs
from util import log

MOPSOV = "https://mopsov.twse.com.tw"
IXBRL_URL = MOPSOV + "/server-java/t164sb01"
# Legacy download form retained only as a last acquisition fallback.
DOWNLOAD_URL = (
    MOPSOV
    + "/server-java/FileDownLoad"
    + "?functionName=t164sb01&step=9"
    + "&co_id={code}&year={year}&season={quarter}&report_id={report_id}"
)
REQUEST_GAP = 1.0
DOC_GAP = 5.0          # doc.twse.com.tw 會擋太密的連線（4 秒一次連抓兩小時被拒絕過一次）
PARSER_VERSION = 3     # 3：合約負債改用 contract_notes 讀表，舊版沒讀到的要重查
UA = "tw-stock-valuation/note-disclosures (+https://roseamyclara.github.io/tw-stock-valuation/)"
BOOK_QUERY = MOPSOV + "/mops/web/ajax_t57sb01_q1"
BOOK_PAGE = MOPSOV + "/mops/web/t57sb01_q1"
DOC_DOWNLOAD = "https://doc.twse.com.tw/server-java/t57sb01"

_PDF_HREF_RE = re.compile(r"""href=["'](/pdf/[^"']+\.pdf)["']""", re.I)
_DOC_FILENAME_RE = re.compile(
    r"(?P<filename>(?P<year>\d{4})(?P<quarter>0[1-4])_"
    r"(?P<code>\d{4,6})_(?P<type>AI[123]|AIA|AE1)\.pdf)",
    re.I,
)

_BUSY_RE = re.compile("稍後|過量|頻繁")

CONTRACT_FIELDS = ("contractCurrent", "contractNoncurrent", "contractTotal")
CUSTOMER_RECEIPT_FIELDS = (
    "customerReceiptsCurrent",
    "customerReceiptsNoncurrent",
    "customerReceiptsTotal",
)


def canon(value: Any) -> str:
    return (
        re.sub(r"\s+", "", str(value or ""))
        .replace("－", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("（", "(")
        .replace("）", ")")
        .lower()
    )


def attr_ci(tag, name: str) -> Any:
    wanted = name.lower()
    for key, value in (tag.attrs or {}).items():
        if str(key).lower() == wanted:
            return value
    return None


def quarter_end(period: str) -> str:
    match = re.fullmatch(r"(\d{4})Q([1-4])", period)
    if not match:
        raise ValueError(period)
    year, quarter = int(match.group(1)), int(match.group(2))
    month_day = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[quarter]
    return f"{year}-{month_day}"


def numeric_text(value: Any) -> float | None:
    s = re.sub(r"\s+", "", str(value or ""))
    if not s or s in {"-", "--", "—", "–", "n/a", "N/A"}:
        return None
    negative = s.startswith("(") and s.endswith(")")
    if negative:
        s = s[1:-1]
    s = s.replace(",", "").replace("$", "").replace("NT$", "")
    s = re.sub(r"[^0-9.\-]", "", s)
    if not s or s in {"-", ".", "-."}:
        return None
    try:
        out = float(s)
    except ValueError:
        return None
    return -out if negative and out > 0 else out


def ix_fact_value(tag) -> int | None:
    nil = str(attr_ci(tag, "xsi:nil") or attr_ci(tag, "nil") or "").lower()
    if nil in {"true", "1"}:
        return None

    raw = numeric_text("".join(tag.stripped_strings))
    if raw is None:
        return None

    try:
        scale = int(attr_ci(tag, "scale") or 0)
    except (TypeError, ValueError):
        scale = 0

    sign = str(attr_ci(tag, "sign") or "")
    if sign.strip() == "-" and raw > 0:
        raw = -raw

    return int(round(raw * (10**scale)))


def is_context(tag) -> bool:
    name = str(getattr(tag, "name", "") or "").lower()
    return name == "context" or name.endswith(":context")


def is_instant(tag) -> bool:
    name = str(getattr(tag, "name", "") or "").lower()
    return name == "instant" or name.endswith(":instant")


def is_ix_number(tag) -> bool:
    name = str(getattr(tag, "name", "") or "").lower()
    return name == "nonfraction" or name.endswith(":nonfraction")


def context_instants(soup: BeautifulSoup) -> dict[str, str]:
    out: dict[str, str] = {}
    for ctx in soup.find_all(is_context):
        context_id = str(attr_ci(ctx, "id") or "").strip()
        if not context_id:
            continue
        # Segment/product/member facts are not company-wide balances.
        if ctx.find(lambda node: str(getattr(node, "name", "")).lower().endswith(("explicitmember", "typedmember"))):
            continue
        instant = ctx.find(is_instant)
        if instant:
            value = " ".join(instant.stripped_strings).strip()
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                out[context_id] = value
    return out


def previous_context(table) -> str:
    """Small nearby text window used to identify note section headings."""
    parts: list[str] = []
    node = table
    for _ in range(12):
        node = node.find_previous(
            ["p", "h1", "h2", "h3", "h4", "h5", "strong", "b", "div", "span"]
        )
        if node is None:
            break
        text = " ".join(node.stripped_strings).strip()
        # Large wrapper divs contain whole pages and create false positives.
        if not text or len(text) > 220:
            continue
        if text not in parts:
            parts.append(text)
        if len(" ".join(parts)) > 600:
            break
    return " ".join(parts)


def is_contract_text(text: str) -> bool:
    """客戶合約的合約負債。IFRS 17 的「保險合約負債」是另一回事（金控可達數兆元），要先排除。"""
    return mentions(text) or "contractliabilit" in re.sub(r"(?:re)?insurancecontracts?liabilit", "", canon(text))


def is_customer_receipt_text(text: str) -> bool:
    c = canon(text)
    chinese = (
        ("客戶" in c and "暫收" in c)
        or "暫收客戶款" in c
    )
    english = any(
        phrase in c
        for phrase in (
            "temporaryreceiptsfromcustomer",
            "temporaryreceiptsfromcustomers",
        )
    )
    return chinese or english


def liquidity(text: str) -> str | None:
    c = canon(text)
    if "非流動" in c or "noncurrent" in c or "non-current" in c:
        return "noncurrent"
    if (
        "流動" in c
        or "currentportion" in c
        or "currentliabilit" in c
    ):
        return "current"
    return None


def unique_target_value(row, instants: dict[str, str], target_date: str) -> int | None:
    values: set[int] = set()
    for fact in row.find_all(is_ix_number):
        context_ref = str(
            attr_ci(fact, "contextref") or attr_ci(fact, "contextRef") or ""
        ).strip()
        if instants.get(context_ref) != target_date:
            continue
        value = ix_fact_value(fact)
        if value is not None:
            values.add(value)
    if len(values) == 1:
        return next(iter(values))
    # Ambiguous rows are deliberately ignored instead of guessing.
    return None


class UnreadableReport(ValueError):
    """掃描圖檔之類，再抓一次也讀不到。"""


class NoReport(RuntimeError):
    """官方站正常回應，但沒有這一期的財報（存託憑證、還沒申報）：不是連線失敗，不該讓整批停下"""


class Throttled(RuntimeError):
    """官方站說下載過量：要停下來等，不換路徑。"""


class NoteValues(dict):
    """Keep ambiguity sticky even if a third duplicate repeats an earlier value."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.conflicts = set()
        self.history: dict[str, dict[str, int | None]] = {}
        self.face: dict[str, list[str]] = {}        # 期別 -> 主表自己列出一行的合約負債類別
        self.why: str | None = None


def merge_value(out: dict[str, int | None], key: str, value: int | None) -> None:
    if value is None or key in getattr(out, "conflicts", set()):
        return
    old = out.get(key)
    if old is None:
        out[key] = value
    elif old != value:
        out[key] = None
        if isinstance(out, NoteValues):
            out.conflicts.add(key)


_RAW_ATTR_RE = re.compile(r"""([\w:-]+)\s*=\s*["']([^"']*)["']""", re.I)
_RAW_CONTEXT_RE = re.compile(
    r'<xbrli:context\b(?P<attrs>[^>]*)>(?P<body>.*?)</xbrli:context>',
    re.I | re.S,
)
_RAW_INSTANT_RE = re.compile(r'<xbrli:instant>([^<]+)</xbrli:instant>', re.I)
_RAW_FACT_RE = re.compile(
    r'<ix:nonfraction\b(?P<attrs>[^>]*)>(?P<body>.*?)</ix:nonfraction>'
    r'|<ix:nonfraction\b(?P<selfattrs>[^>]*)/>',
    re.I | re.S,
)
_RAW_TAG_RE = re.compile(r'<[^>]+>', re.S)


def raw_attrs(value: str) -> dict[str, str]:
    return {key.lower(): val for key, val in _RAW_ATTR_RE.findall(value)}


def decode_ixbrl_bytes(blob: bytes) -> str:
    """Decode MOPS bytes from content, because the declared charset is unreliable."""
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        return blob.decode("big5hkscs", errors="replace")


def regex_context_instants(document: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in _RAW_CONTEXT_RE.finditer(document):
        attrs = raw_attrs(match.group("attrs"))
        context_id = attrs.get("id")
        if re.search(r"<(?:[\w-]+:)?(?:explicitMember|typedMember)\b", match.group("body"), re.I):
            continue
        instant = _RAW_INSTANT_RE.search(match.group("body"))
        if not context_id or not instant:
            continue
        value = instant.group(1).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            out[context_id] = value
    return out


def raw_fact_value(body: str | None, attrs: dict[str, str]) -> int | None:
    if body is None:
        return None
    if (attrs.get("xsi:nil") or attrs.get("nil") or "").lower() in {"true", "1"}:
        return None
    value = numeric_text(_RAW_TAG_RE.sub("", body))
    if value is None:
        return None
    try:
        scale = int(attrs.get("scale") or 0)
    except ValueError:
        scale = 0
    if attrs.get("sign") == "-" and value > 0:
        value = -value
    return int(round(value * (10 ** scale)))


def parse_ixbrl_facts_regex(document: str, period: str) -> dict[str, int | None]:
    """Regex-first extraction avoids HTML tree repair dropping inline-XBRL facts."""
    instants = regex_context_instants(document)
    target = quarter_end(period)
    out = empty_note_values()

    for match in _RAW_FACT_RE.finditer(document):
        attrs = raw_attrs(match.group("attrs") or match.group("selfattrs") or "")
        if instants.get(attrs.get("contextref", "")) != target:
            continue

        concept = attrs.get("name", "")
        local = canon(concept.split(":")[-1])
        value = raw_fact_value(match.group("body"), attrs)
        if value is None:
            continue

        # For generic note concepts (e.g. ContractLiabilities), the visible
        # row label immediately BEFORE the fact tells whether it is current.
        # Never inspect the following row: that can contain an unrelated
        # non-current customer-receipt fact and contaminate classification.
        around = document[max(0, match.start() - 500): match.start()]
        around_text = canon(_RAW_TAG_RE.sub(" ", around))

        if is_contract_text(local):
            is_noncurrent = (
                "noncurrent" in local
                or "非流動負債" in around_text
                or "noncurrentliabilit" in around_text
            )
            is_current = (
                not is_noncurrent
                and (
                    "currentcontractliabilit" in local
                    or "contractliabilitiescurrent" in local
                    or "流動負債" in around_text
                    or "currentliabilit" in around_text
                )
            )
            if is_noncurrent:
                merge_value(out, "contractNoncurrent", value)
            elif is_current:
                merge_value(out, "contractCurrent", value)
            else:
                merge_value(out, "contractTotal", value)
            continue

        is_customer_receipt = any(
            token in local
            for token in (
                "temporaryreceiptsfromcustomer",
                "temporaryreceiptsfromcustomers",
                        )
        )
        if is_customer_receipt:
            is_noncurrent = "noncurrent" in local
            is_current = not is_noncurrent and "current" in local
            if is_noncurrent:
                merge_value(out, "customerReceiptsNoncurrent", value)
            elif is_current:
                merge_value(out, "customerReceiptsCurrent", value)
            else:
                merge_value(out, "customerReceiptsTotal", value)

    if (
        out["contractTotal"] is None
        and out["contractCurrent"] is not None
        and out["contractNoncurrent"] is not None
    ):
        out["contractTotal"] = out["contractCurrent"] + out["contractNoncurrent"]
    if (
        out["customerReceiptsTotal"] is None
        and out["customerReceiptsCurrent"] is not None
        and out["customerReceiptsNoncurrent"] is not None
    ):
        out["customerReceiptsTotal"] = (
            out["customerReceiptsCurrent"] + out["customerReceiptsNoncurrent"]
        )
    return out


def debug_raw_ixbrl_facts(document: str, period: str) -> list[str]:
    instants = regex_context_instants(document)
    target = quarter_end(period)
    target_refs = {ref for ref, value in instants.items() if value == target}
    lines = [
        f"raw-debug {period}: contexts={len(instants)} targetRefs={len(target_refs)}"
    ]
    candidates: list[str] = []
    for match in _RAW_FACT_RE.finditer(document):
        attrs = raw_attrs(match.group("attrs") or match.group("selfattrs") or "")
        name = attrs.get("name", "")
        local = canon(name.split(":")[-1])
        if not any(
            token in local
            for token in ("contract", "liabil", "temporary", "receipt", "customer", "advance")
        ):
            continue
        cref = attrs.get("contextref", "")
        value = raw_fact_value(match.group("body"), attrs)
        candidates.append(
            f"{name} context={cref} instant={instants.get(cref)} value={value}"
        )
        if len(candidates) >= 40:
            break
    lines.extend(candidates or ["raw-debug: no matching concept names"])
    return lines


def parse_ixbrl_html_dom(html: str, period: str) -> dict[str, int | None]:
    soup = BeautifulSoup(html, "html.parser")
    instants = context_instants(soup)
    target = quarter_end(period)

    out: dict[str, int | None] = empty_note_values()

    for table in soup.find_all("table"):
        context = previous_context(table)
        context_contract = is_contract_text(context)
        context_customer = is_customer_receipt_text(context)
        section_kind: str | None = (
            "customer" if context_customer else "contract" if context_contract else None
        )

        for row in table.find_all("tr"):
            row_text = " ".join(row.stripped_strings)

            # Some iXBRL renderers put the note-section heading in a table row
            # immediately before the numeric rows. Track that section even if
            # the heading row itself has no ix:nonFraction facts.
            if is_customer_receipt_text(row_text):
                section_kind = "customer"
            elif is_contract_text(row_text) and not is_customer_receipt_text(row_text):
                section_kind = "contract"

            facts = row.find_all(is_ix_number)
            if not facts:
                continue

            value = unique_target_value(row, instants, target)
            if value is None:
                continue

            fact_names = " ".join(str(attr_ci(f, "name") or "") for f in facts)
            direct_contract = is_contract_text(row_text) or is_contract_text(fact_names)
            direct_customer = (
                is_customer_receipt_text(row_text)
                or is_customer_receipt_text(fact_names)
            )

            row_contract_context = context_contract or section_kind == "contract"
            row_customer_context = context_customer or section_kind == "customer"

            # Contract-liability note row.
            if direct_contract or (
                row_contract_context
                and any(x in canon(row_text) for x in ("流動", "current", "合計", "total"))
            ):
                liq = liquidity(row_text + " " + fact_names)
                if liq == "current":
                    merge_value(out, "contractCurrent", value)
                elif liq == "noncurrent":
                    merge_value(out, "contractNoncurrent", value)
                else:
                    merge_value(out, "contractTotal", value)
                continue

            # Customer temporary receipts / customer advances.
            # Rows such as "Current portion" rely on the immediately preceding
            # note-section heading to establish that they belong to customer receipts.
            if direct_customer or (
                row_customer_context
                and any(
                    token in canon(row_text)
                    for token in ("流動", "current", "非流動", "noncurrent", "合計", "total")
                )
            ):
                liq = liquidity(row_text + " " + fact_names)
                if liq == "current":
                    merge_value(out, "customerReceiptsCurrent", value)
                elif liq == "noncurrent":
                    merge_value(out, "customerReceiptsNoncurrent", value)
                else:
                    merge_value(out, "customerReceiptsTotal", value)

    if (
        out["contractTotal"] is None
        and out["contractCurrent"] is not None
        and out["contractNoncurrent"] is not None
    ):
        out["contractTotal"] = (
            out["contractCurrent"] + out["contractNoncurrent"]
        )

    if (
        out["customerReceiptsTotal"] is None
        and out["customerReceiptsCurrent"] is not None
        and out["customerReceiptsNoncurrent"] is not None
    ):
        out["customerReceiptsTotal"] = (
            out["customerReceiptsCurrent"]
            + out["customerReceiptsNoncurrent"]
        )

    return out


def parse_ixbrl_html(html: str, period: str) -> dict[str, int | None]:
    """Use raw facts first; visible-table parsing only fills remaining gaps."""
    primary = parse_ixbrl_facts_regex(html, period)
    fallback = parse_ixbrl_html_dom(html, period)
    for key, value in fallback.items():
        if key not in primary.conflicts and primary.get(key) is None and value is not None:
            primary[key] = value

    if (
        primary["contractTotal"] is None
        and primary["contractCurrent"] is not None
        and primary["contractNoncurrent"] is not None
    ):
        primary["contractTotal"] = (
            primary["contractCurrent"] + primary["contractNoncurrent"]
        )
    if (
        primary["customerReceiptsTotal"] is None
        and primary["customerReceiptsCurrent"] is not None
        and primary["customerReceiptsNoncurrent"] is not None
    ):
        primary["customerReceiptsTotal"] = (
            primary["customerReceiptsCurrent"]
            + primary["customerReceiptsNoncurrent"]
        )
    return primary


def debug_ixbrl_html(html: str, period: str) -> list[str]:
    """Compact diagnostics for one real filing; avoids dumping the document."""
    soup = BeautifulSoup(html, "html.parser")
    instants = context_instants(soup)
    target = quarter_end(period)
    target_refs = {ref for ref, instant in instants.items() if instant == target}
    facts = soup.find_all(is_ix_number)
    target_facts = [
        fact
        for fact in facts
        if str(attr_ci(fact, "contextref") or "").strip() in target_refs
    ]

    lines = [
        (
            f"debug {period}: contexts={len(instants)} "
            f"targetRefs={len(target_refs)} facts={len(facts)} "
            f"targetFacts={len(target_facts)} tables={len(soup.find_all('table'))}"
        )
    ]

    keys = ("合約負債", "contract liabil", "暫收客戶", "temporary receipt", "customer")
    found_rows = 0
    for row in soup.find_all("tr"):
        text_value = " ".join(row.stripped_strings)
        low = text_value.lower()
        if not any(key.lower() in low for key in keys):
            continue
        row_facts = row.find_all(is_ix_number)
        details = []
        for fact in row_facts[:8]:
            details.append(
                (
                    str(attr_ci(fact, "name") or "?"),
                    str(attr_ci(fact, "contextref") or "?"),
                    "".join(fact.stripped_strings)[:80],
                    str(attr_ci(fact, "scale") or "0"),
                )
            )
        lines.append(
            f"row[{found_rows}] {text_value[:700]} facts={details}"
        )
        found_rows += 1
        if found_rows >= 12:
            break

    if found_rows == 0:
        full_text = " ".join(soup.stripped_strings)
        low = full_text.lower()
        for key in keys:
            idx = low.find(key.lower())
            if idx >= 0:
                lines.append(
                    f"text-snippet {key}: {full_text[max(0, idx-220):idx+700]}"
                )
    return lines


def ixbrl_documents(content: bytes) -> list[str]:
    blobs: list[bytes] = []
    if content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                lower = name.lower()
                if lower.endswith((".html", ".htm", ".xhtml")):
                    blobs.append(archive.read(name))
    else:
        blobs = [content]

    docs: list[str] = []
    for blob in blobs:
        if b"ix:nonFraction" not in blob and b"ix:nonfraction" not in blob.lower():
            continue
        docs.append(decode_ixbrl_bytes(blob))
    return docs



def empty_note_values() -> dict[str, int | None]:
    return NoteValues({
        "contractCurrent": None,
        "contractNoncurrent": None,
        "contractTotal": None,
        "customerReceiptsCurrent": None,
        "customerReceiptsNoncurrent": None,
        "customerReceiptsTotal": None,
    })


def note_values_present(values: dict[str, int | None]) -> bool:
    return any(value is not None for value in values.values())


def split_period_for_pdf(period: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{4})Q([1-4])", period)
    if not match:
        raise ValueError(period)
    return int(match.group(1)), int(match.group(2))


def roc_period_label(period: str) -> tuple[int, str]:
    year, quarter = split_period_for_pdf(period)
    label = {1: "第一季", 2: "第二季", 3: "第三季", 4: "第四季"}[quarter]
    return year - 1911, label


def report_filename_from_book_html(html: str, code: str, period: str) -> str | None:
    roc_year, quarter_label = roc_period_label(period)
    soup = BeautifulSoup(html, "html.parser")
    wanted_period = canon(f"{roc_year}年{quarter_label}")

    for row in soup.find_all("tr"):
        text_value = " ".join(row.stripped_strings)
        key = canon(text_value)
        if code not in key or wanted_period not in key:
            continue
        if "ifrss合併財報" not in key and "合併財務報告" not in key:
            continue
        if "英文" in key or "english" in key:
            continue
        match = re.search(r"([A-Za-z0-9_.-]+\.pdf)", str(row), flags=re.I)
        if match:
            return match.group(1)

    for row in soup.find_all("tr"):
        text_value = " ".join(row.stripped_strings)
        key = canon(text_value)
        if code not in key or wanted_period not in key or "英文" in key:
            continue
        matches = re.findall(r"([A-Za-z0-9_.-]+\.pdf)", str(row), flags=re.I)
        preferred = [filename for filename in matches if "_A11" in filename.upper()]
        if len(preferred) == 1:
            return preferred[0]
    return None


def pdf_amount_multiplier(text: str) -> int:
    """以「單位：…」為準。附註內文提到的「百萬元」不是整份財報的單位（鴻海曾因此多乘 1,000）。"""
    compact = canon(text)
    stated = re.findall(r"單位[:：][^。;；]{0,20}?(百萬元|仟元|千元)", compact)
    if stated:
        return 1_000_000 if stated.count("百萬元") * 2 > len(stated) else 1_000
    if "millionsofnewtaiwandollars" in compact:
        return 1_000_000
    if "thousandsofnewtaiwandollars" in compact:
        return 1_000
    if "仟元" in compact or "千元" in compact:
        return 1_000
    if "百萬元" in compact:
        return 1_000_000
    raise ValueError("財報 PDF 找不到明確的仟元／千元金額單位")


def first_money_after_label(text: str, label_start: int, window: int = 420) -> int | None:
    chunk = text[label_start : label_start + window]
    match = re.search(r"(?<!\d)(\d{1,3}(?:,\d{3})+)(?!\d)", chunk)
    if not match:
        return None
    return int(match.group(1).replace(",", ""))



# Text fallback accepts only dated table rows, never numbers from prose.
_DATE_RE = re.compile(r"(\d{3,4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_MONEY_RE = re.compile(r"(?<![\w.])(?:\(?-?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?|\(?-?\d+(?:\.\d+)?\)?|[—–-])(?![\w.])")


def table_dates(text: str) -> list[str]:
    dates = []
    for year, month, day in _DATE_RE.findall(text):
        y = int(year)
        dates.append(f"{y + 1911 if y < 1911 else y:04d}-{int(month):02d}-{int(day):02d}")
    # English reports use Month DD, YYYY column headings.
    for match in re.finditer(r"(March|June|September|December)\s+(\d{1,2}),?\s+(\d{4})", text, re.I):
        month = {"march": 3, "june": 6, "september": 9, "december": 12}[match[1].lower()]
        dates.append(f"{int(match[3]):04d}-{month:02d}-{int(match[2]):02d}")
    return dates


def parse_pdf_note_text(text: str, period: str) -> dict[str, int | None]:
    multiplier = pdf_amount_multiplier(text)
    out = empty_note_values()
    target = quarter_end(period)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
    dates: list[str] = []
    customer_section = False
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        # PDF labels commonly wrap inside a parenthetical classification.
        for _ in range(2):
            if canon(line).count("(") <= canon(line).count(")") or index >= len(lines):
                break
            line += " " + lines[index]
            index += 1
        found_dates = table_dates(line)
        if found_dates:
            dates = found_dates
            # Extraction can put each date on its own line.
            while index < len(lines) and table_dates(lines[index]):
                dates.extend(table_dates(lines[index]))
                index += 1
            continue
        if re.match(r"^[（(][一二三四五六七八九十]+[）)]", line):
            customer_section = is_customer_receipt_text(line)
            dates = []
            continue
        if is_customer_receipt_text(line) and not _MONEY_RE.search(line):
            customer_section = True
            dates = []
            continue
        if target not in dates or len(dates) < 2 or len(set(dates)) != len(dates):
            continue
        is_contract = is_contract_text(line)
        is_customer = is_customer_receipt_text(line) or customer_section
        # No recognition of revenue rollforwards, generic deposits or narrative.
        label = re.split(r"\$|(?<!\w)\d{1,3},\d{3}", line, maxsplit=1)[0]
        if is_contract:
            if not re.match(r"^(?:合約負債|contract\s+liabilit)", line, re.I):
                continue
            key_prefix = "contract"
        elif is_customer and (liquidity(label) or canon(label) in {"合計", "total", ""}):
            key_prefix = "customerReceipts"
        else:
            continue
        # Label may wrap before the table amounts. Stop at another labelled row.
        block = line
        while index < len(lines) and len(_MONEY_RE.findall(block)) < len(dates):
            following = lines[index]
            if table_dates(following) or is_contract_text(following) or liquidity(following):
                break
            if re.search(r"[0-9,]", following) and not re.fullmatch(r"[\d,.$()\s—–-]+", following):
                break
            block += " " + following
            index += 1
        amounts = _MONEY_RE.findall(block)
        if len(amounts) != len(dates):
            continue
        raw = numeric_text(amounts[dates.index(target)])
        if raw is None:
            continue
        liq = liquidity(label)
        suffix = "Noncurrent" if liq == "noncurrent" else "Current" if liq == "current" else "Total"
        merge_value(out, key_prefix + suffix, int(round(raw * multiplier)))
        # A generic balance disclosed as classified within current liabilities
        # is also an explicitly disclosed total, not an assumption of zero noncurrent.
        if is_contract and re.search(r"合約負債[（(]|contract liabilit(?:y|ies)\s*\(", label, re.I):
            merge_value(out, "contractTotal", int(round(raw * multiplier)))
    for prefix in ("contract", "customerReceipts"):
        if out[prefix + "Total"] is None and out[prefix + "Current"] is not None and out[prefix + "Noncurrent"] is not None:
            out[prefix + "Total"] = out[prefix + "Current"] + out[prefix + "Noncurrent"]
    return out


def pdf_pages(content: bytes) -> list[str]:
    import pymupdf

    if not content.startswith(b"%PDF"):
        raise ValueError("官方電子書下載內容不是 PDF")
    document = pymupdf.open(stream=content, filetype="pdf")
    try:
        return [page.get_text("text", sort=True) or "" for page in document]
    finally:
        document.close()


def parse_report_pages(pages: list[str], period: str) -> NoteValues:
    """財報全文 → 這一期的附註金額；同一份財報裡其他日期的合約負債放在 .history。"""
    pages = [tidy(page) for page in pages]
    if sum(len(squeeze(page)) for page in pages) < 3000 or not any("會計" in squeeze(page) for page in pages):
        raise UnreadableReport("財報 PDF 是掃描圖檔或亂碼，沒有文字可讀")
    out = empty_note_values()
    contracts = [page for page in pages if is_contract_text(page)]
    receipts = [page for page in pages if is_customer_receipt_text(page)]
    if not contracts and not receipts:
        out.why = "not_mentioned"
        return out
    factor = unit_factor(pages)
    if unit_mismatch(pages):
        log(f"  {period} 附註金額的單位和主表不同，不採用，需要人工看")
        out.why = "unreadable"
        return out
    contract = read_contract(contracts, factor)
    if receipts:
        head = "單位：新台幣" + ("百萬元" if factor == 1_000_000 else "仟元")
        old = parse_pdf_note_text(head + "\n" + "\n".join(receipts), period)
        for key in CUSTOMER_RECEIPT_FIELDS:
            out[key] = old[key]
    for key, value in contract_row(contract["dates"].get(quarter_end(period))).items():
        out[key] = value
    names = {"current": "contractCurrent", "noncurrent": "contractNoncurrent"}
    out.face = {f"{day[:4]}Q{int(day[5:7]) // 3}": [names[k] for k in kinds] for day, kinds in contract["face"].items()}
    out.history = {
        f"{day[:4]}Q{int(day[5:7]) // 3}": contract_row(row)
        for day, row in contract["dates"].items() if day != quarter_end(period)
    }
    if all(out[key] is None for key in CONTRACT_FIELDS):
        out.why = blank_reason(contract, pages, period)
    return out


def blank_reason(contract: dict[str, Any], pages: list[str], period: str) -> str:
    """寫明沒有／表上這一期是「-」／財報沒有揭露餘額／有提到但讀不出金額"""
    if contract["none"]:
        return "stated_none"
    if quarter_end(period) in contract["nil"]:
        return "nil"
    return "unreadable" if any(about_balance(page) for page in pages) else "not_mentioned"


def contract_row(row: dict[str, int | None] | None) -> dict[str, int | None]:
    row = row or {}
    return {"contractCurrent": row.get("current"), "contractNoncurrent": row.get("noncurrent"), "contractTotal": row.get("total")}


def parse_pdf_report(content: bytes, period: str) -> NoteValues:
    return parse_report_pages(pdf_pages(content), period)


def select_quarter_pdf_filename(html: str, code: str, period: str) -> str | None:
    """合併財報（AI1）優先；沒有子公司的公司只有個別／個體財報（AI3、AI2）。英文版不用。"""
    year, quarter = split_period_for_pdf(period)
    found = {
        match.group("type").upper(): match.group("filename")
        for match in _DOC_FILENAME_RE.finditer(html)
        if match.group("year") == str(year)
        and int(match.group("quarter")) == quarter
        and match.group("code") == code
    }
    return next((found[kind] for kind in ("AI1", "AI3", "AI2") if kind in found), None)


class NoteClient:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": UA,
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7",
            }
        )
        self.last_hit = 0.0
        self.doc_gap = DOC_GAP
        self.throttled = 0

    def wait(self, gap: float = REQUEST_GAP) -> None:
        elapsed = time.monotonic() - self.last_hit
        if elapsed < gap:
            time.sleep(gap - elapsed)
        self.last_hit = time.monotonic()

    def doc(self, method: str, url: str, **kwargs) -> requests.Response:
        """doc.twse.com.tw：單線、每次請求至少隔 doc_gap 秒；連線失敗才重試。"""
        last_error: Exception | None = None
        for attempt in range(3):
            if attempt:
                time.sleep(20 * attempt)
            self.wait(self.doc_gap)
            try:
                response = self.session.request(method, url, timeout=120, **kwargs)
                if response.status_code in (403, 429):
                    raise Throttled(f"HTTP {response.status_code}")
                response.raise_for_status()
                return response
            except requests.RequestException as exc:
                if re.search("Forbidden|not allowed", str(exc)):
                    raise Throttled("官方站暫時拒絕連線") from exc
                last_error = exc
        raise RuntimeError(f"doc.twse.com.tw 連線失敗：{last_error}")

    def slow_down(self) -> None:
        """被限流：放慢並停一段時間（連續被擋就停更久）。"""
        self.throttled += 1
        self.doc_gap = min(20.0, self.doc_gap * 1.3)
        time.sleep(min(900, 90 * self.throttled))

    def financial_report_pdf(self, code: str, period: str) -> tuple[bytes, str]:
        """Download the official quarterly PDF through doc.twse.com.tw."""
        year, _quarter = split_period_for_pdf(period)
        query = {"step": "1", "colorchg": "1", "co_id": code, "year": str(year - 1911), "mtype": "A"}
        listing = self.doc("GET", DOC_DOWNLOAD, params=query).content.decode("big5", errors="replace")
        if ".pdf" not in listing and "check2858" in listing:    # 金控先出現「選母公司或子公司」的頁面，要再選一次
            listing = self.doc("GET", DOC_DOWNLOAD, params={**query, "check2858": "Y"}).content.decode("big5", errors="replace")
        filename = select_quarter_pdf_filename(listing, code, period)
        if not filename:
            if ".pdf" not in listing and _BUSY_RE.search(listing):
                raise Throttled("財報索引：下載過量")
            raise FileNotFoundError(f"{code} {period} 官方文件索引找不到季度財報")

        # Official endpoint returns a short HTML launcher first. The actual
        # session-bound PDF lives at the /pdf/ URL inside that response.
        launch = self.doc("POST", DOC_DOWNLOAD, data={
            "step": "9", "kind": "A", "co_id": code, "filename": filename, "colorchg": "1",
            "DEBUG": "", "SKEY1": "", "SKEY2": "", "YEAR": "", "MDATE": "", "TYPE": "",
        }).content.decode("big5", errors="replace")
        href = _PDF_HREF_RE.search(launch)
        if not href:
            if _BUSY_RE.search(launch):
                raise Throttled("財報下載：下載過量")
            raise ValueError(f"{code} {period} step=9 沒有回傳暫時 PDF 連結")
        pdf = self.doc("GET", urljoin("https://doc.twse.com.tw", href.group(1))).content
        if not pdf.startswith(b"%PDF"):
            raise ValueError(f"{code} {period} 官方下載結果不是 PDF")
        self.throttled = 0
        return pdf, filename

    def download(self, code: str, period: str) -> tuple[bytes, str]:
        """Fetch the complete official inline-XBRL filing, consolidated first."""
        year, quarter_text = period.split("Q")
        quarter = int(quarter_text)
        last_error: Exception | None = None

        for report_id in ("C",):
            params = {
                "step": "1",
                "CO_ID": code,
                "SYEAR": year,
                "SSEASON": str(quarter),
                "REPORT_ID": report_id,
            }
            for attempt in range(3):
                if attempt:
                    time.sleep(1.5 * attempt)
                self.wait()
                try:
                    response = self.session.get(
                        IXBRL_URL,
                        params=params,
                        timeout=60,
                        allow_redirects=True,
                        headers={
                            "Referer": f"{MOPSOV}/mops/web/t203sb01",
                            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                        },
                    )
                    response.raise_for_status()
                    content = response.content
                    decoded = decode_ixbrl_bytes(content)
                    if "檔案不存在" in decoded:
                        break
                    if re.search(r"<ix:nonfraction\b", decoded, re.I):
                        return content, report_id
                    last_error = RuntimeError(
                        "官方 t164sb01 回傳內容不是完整 iXBRL"
                    )
                except requests.RequestException as exc:
                    last_error = exc

        # Old download contract is kept only as a compatibility fallback.
        for report_id in ("C",):
            url = DOWNLOAD_URL.format(
                code=code,
                year=year,
                quarter=quarter,
                report_id=report_id,
            )
            self.wait()
            try:
                response = self.session.get(
                    url,
                    timeout=60,
                    allow_redirects=True,
                    headers={
                        "Referer": f"{MOPSOV}/mops/web/t203sb01",
                        "Accept": "text/html,application/xhtml+xml,application/zip,*/*;q=0.8",
                    },
                )
                response.raise_for_status()
                content = response.content
                decoded = decode_ixbrl_bytes(content)
                if content[:2] == b"PK" or re.search(
                    r"<ix:nonfraction\b", decoded, re.I
                ):
                    return content, report_id
            except requests.RequestException as exc:
                last_error = exc

        if last_error is None:
            raise NoReport(f"{code} {period} 官方沒有這一期的電子財報")
        raise RuntimeError(f"{code} {period} iXBRL 下載失敗：{last_error}")

def parse_report(content: bytes, period: str) -> dict[str, int | None]:
    docs = ixbrl_documents(content)
    if not docs:
        raise ValueError("檔案內找不到 iXBRL 文件")

    merged: dict[str, int | None] = empty_note_values()
    for doc in docs:
        parsed = parse_ixbrl_html(doc, period)
        for key, value in parsed.items():
            merge_value(merged, key, value)

        if (
            merged.get("contractCurrent") is None
            or merged.get("customerReceiptsTotal") is None
        ):
            visible_text = BeautifulSoup(doc, "html.parser").get_text("\n")
            if is_contract_text(visible_text) or is_customer_receipt_text(visible_text):
                try:
                    visible_values = parse_pdf_note_text(visible_text, period)
                except ValueError:
                    visible_values = empty_note_values()
                for key, value in visible_values.items():
                    if key not in merged.conflicts and merged.get(key) is None and value is not None:
                        merged[key] = value
    return merged


def apply_disclosures(
    row: dict[str, Any],
    parsed: dict[str, int | None],
    report_id: str,
    source: str = "mops_ixbrl",
    *,
    complete: bool = True,
) -> None:
    """Merge note values while distinguishing 'not disclosed' from 'not scanned yet'."""
    status = row.setdefault("status", {})
    if row.pop("contractHold", None):       # 重新讀過了，用新的結果重新檢查
        row.pop("contractWhy", None)

    contract_keys = CONTRACT_FIELDS
    drop_face_zero(row, parsed)
    listed = [row[k] for k in ("contractCurrent", "contractNoncurrent")
              if row.get(k) is not None and row.get(f"{k}Source") in (None, "balance_sheet")]
    for key in contract_keys:
        note_value = parsed.get(key)
        # 附註「總額」不可能比主表列出的部分還小；那是只涵蓋一部分的數字（例如關係人）
        if key == "contractTotal" and note_value is not None and note_value < sum(listed):
            note_value = None
        row[f"{key}Note"] = note_value
        existing_source = row.get(f"{key}Source")
        is_main = row.get(key) is not None and existing_source in (None, "balance_sheet")
        if is_main:
            row[f"{key}Source"] = "balance_sheet"
        elif note_value is not None:
            row[key] = note_value
            row[f"{key}Source"] = "notes"
            status[key] = "reported_in_notes"
        else:
            row.setdefault(key, None)
            if row.get(key) is not None and existing_source in {"pdf_notes", "ixbrl_notes"}:
                row[f"{key}Source"] = "notes"

    row["data_source"] = next(
        (row.get(f"{key}Source") for key in contract_keys if row.get(key) is not None), None)
    for key in CUSTOMER_RECEIPT_FIELDS:
        value = parsed.get(key)
        if value is not None:
            row[key] = value
            row[f"{key}Source"] = "notes"
            status[key] = "reported_in_notes"
        elif row.get(key) is None:
            row[key] = None
            row[f"{key}Source"] = None
            status[key] = "not_disclosed" if complete else "pending_pdf"

    row["notesCheckedAt"] = now_taipei().isoformat(timespec="seconds")
    row["notesReportType"] = "consolidated" if report_id == "C" else "standalone"
    row["notesSource"] = source
    row["notesChecked"] = bool(complete)
    row["notesParserVersion"] = PARSER_VERSION
    why = getattr(parsed, "why", None)
    if any(row.get(key) is not None for key in contract_keys):
        row.pop("contractWhy", None)
    elif why:
        row["contractWhy"] = why
    if complete:
        row.pop("notesStatus", None)
    else:
        row["notesStatus"] = "pdf_pending"

def drop_face_zero(row: dict[str, Any], values: dict[str, int | None]) -> None:
    """官方電子檔的 0 是主表沒有這一行（晶技的合約負債帳列其他流動負債）；附註寫了金額就用附註的"""
    if row.get("contractCurrent") == 0 and row.get("contractCurrentSource") in (None, "balance_sheet") and values.get("contractCurrent"):
        row["contractCurrent"] = row["contractCurrentSource"] = None


def note_face(row: dict[str, Any], kinds: list[str] | None) -> None:
    """記下財報的資產負債表自己列出哪一類合約負債（官方電子檔有時沒給），自動檢查會用到"""
    if kinds:
        row["contractOnFace"] = sorted(kinds)
    else:
        row.pop("contractOnFace", None)


def apply_history(
    periods: dict[str, dict[str, Any]], parsed: dict[str, int | None], filename: str,
) -> list[str]:
    """一份財報同時列去年底與去年同期：那兩期還沒有合約負債時一起補上。"""
    filled = []
    for period, values in getattr(parsed, "history", {}).items():
        row = periods.get(period)
        if row is None or row.get("contractHold"):
            continue
        drop_face_zero(row, values)
        if row.get("contractCurrent") is not None or row.get("contractTotal") is not None:
            continue
        listed, noted = row.get("contractNoncurrent"), values.get("contractNoncurrent")
        if None not in (listed, noted) and listed != noted:
            continue        # 和主表的非流動部分對不上（可能重編過），不混在一起
        for key, value in values.items():
            if value is not None and row.get(key) is None:
                row[key] = row[f"{key}Note"] = value
                row[f"{key}Source"] = "notes"
                row.setdefault("status", {})[key] = "reported_in_notes"
        row["data_source"] = "notes"
        row["contractFrom"] = filename
        note_face(row, getattr(parsed, "face", {}).get(period))
        row.pop("contractWhy", None)
        filled.append(period)
    return filled


def refresh_operating_latest(
    meta: dict[str, dict[str, Any]],
    codes: list[str],
) -> None:
    all_codes = sorted(meta)
    docs = load_docs(all_codes)
    write_json(
        LATEST_OUT,
        build_latest(meta, docs),
        compact=True,
    )


def period_candidates(args, latest_period: tuple[int, int]) -> list[str]:
    if args.years > 0:
        return periods_for(args.years, latest_period)
    latest = period_key(*latest_period)
    return sorted({latest, previous_quarter(latest), previous_year(latest)})


def files_report(meta_row: dict[str, Any], period: str) -> bool:
    """興櫃公司只要申報半年報與年報，沒有第一、三季財報。"""
    return meta_row.get("m") != "esb" or period[-1] in "24"


def listed_on_face(row: dict[str, Any]) -> bool:
    """資產負債表主表已經列出合約負債，不必再查附註；只列非流動的（例如友達）還是要查流動部分。"""
    return any(row.get(k) is not None and row.get(f"{k}Source") in (None, "balance_sheet") for k in ("contractCurrent", "contractTotal"))


def plan_jobs(
    docs: dict[str, dict[str, Any]],
    meta: dict[str, dict[str, Any]],
    latest: str,
    *,
    refresh: bool = False,
    max_listed: int = 20,
) -> list[tuple[str, str]]:
    """要讀哪些財報、先後順序。

    1. 合約負債空白的公司：最近一份財報（一份就有本期、去年底、去年同期）
    2. 附註查到數字的公司：上一季財報（算季增率用）
    3. 主表已列出合約負債的公司：只為了找客戶暫收款，每次最多 max_listed 份
    同一組裡市值大的先。
    """
    first, second, third = [], [], []
    for code, stock in meta.items():
        periods = (docs.get(code) or {}).get("periods") or {}
        period = latest if files_report(stock, latest) else previous_quarter(latest)
        row = periods.get(period) or {}
        fresh = row.get("notesChecked") and not refresh
        rank = (row.get("notesStatus") == "retry", -(stock.get("cap") or 0), code)     # 上次抓不到的排同組最後
        if listed_on_face(row):
            if not fresh or (row.get("notesParserVersion") or 0) < 2:
                third.append((rank, period))
        elif not fresh or row.get("notesParserVersion") != PARSER_VERSION:
            first.append((rank, period))
        elif any(row.get(k) is not None for k in CONTRACT_FIELDS):
            before = previous_quarter(period)
            old = periods.get(before) or {}
            if files_report(stock, before) and not any(old.get(k) for k in CONTRACT_FIELDS) \
                    and old.get("notesParserVersion") != PARSER_VERSION:
                second.append((rank, before))
    return [(rank[-1], period) for group in (first, second, sorted(third)[:max(0, max_listed)])
            for rank, period in sorted(group)]


def read_one(client: NoteClient, code: str, period: str) -> tuple[NoteValues, str, str | None, bool]:
    """讀一份財報。回傳 (金額, 來源, PDF 檔名, 是否查完)。PDF 讀不到才用 iXBRL。"""
    why: str | None = None
    filename: str | None = None
    try:
        content, filename = client.financial_report_pdf(code, period)
        return parse_pdf_report(content, period), "mops_pdf_notes", filename, True
    except UnreadableReport:
        why = "unreadable"
    except FileNotFoundError:
        why = None
    try:
        content, _ = client.download(code, period)
    except NoReport:
        if why is None:
            raise
        parsed = empty_note_values()        # 只有掃描圖檔的 PDF：查過了，讀不到
        parsed.why = why
        return parsed, "mops_pdf_notes", filename, True
    parsed = parse_report(content, period)
    if not any(parsed.get(key) is not None for key in CONTRACT_FIELDS):
        parsed.why = why
    return parsed, "mops_ixbrl", filename, why is not None or parsed.why is None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codes", default="", help="只處理指定股票，逗號分隔；留空表示全市場漸進處理")
    parser.add_argument("--years", type=int, default=0, help="指定股票要回補幾年；0 表示最新季、上季及去年同期")
    parser.add_argument("--max-pdf", type=int, default=150, help="本次最多讀幾份財報")
    parser.add_argument("--max-minutes", type=float, default=90, help="本次最多跑幾分鐘")
    parser.add_argument("--max-listed", type=int, default=20, help="主表已有合約負債的公司，本次最多讀幾份（找客戶暫收款）")
    parser.add_argument("--refresh", action="store_true", help="查過的也重新檢查")
    parser.add_argument("--require-tsmc", action="store_true", help="要求 2330 的 2026Q2 附註基準資料必須抓到")
    args = parser.parse_args()

    latest_rows = read_json(DATA_DIR / "latest.json", []) or []
    meta = {
        str(row.get("c")): row
        for row in latest_rows
        if len(str(row.get("c") or "")) == 4 and str(row.get("c") or "").isdigit()
    }
    if not meta:
        raise SystemExit("latest.json 沒有股票母體")
    selected = {x.strip() for x in args.codes.split(",") if x.strip()}
    codes = [code for code in sorted(meta) if not selected or code in selected]

    latest_period = latest_completed_period(now_taipei().date())
    docs = load_docs(codes)
    if selected:
        periods = period_candidates(args, latest_period)
        if args.require_tsmc:
            periods = sorted(set(periods) | {"2026Q2", "2025Q2"})
        jobs = [
            (code, period) for code in codes for period in sorted(periods, reverse=True)
            if files_report(meta[code], period)
            and (args.refresh or not (docs[code].get("periods", {}).get(period) or {}).get("notesChecked"))
        ]
    else:
        jobs = plan_jobs(docs, meta, period_key(*latest_period), refresh=args.refresh, max_listed=args.max_listed)
    waiting = len(jobs)
    if args.max_pdf > 0:
        jobs = jobs[: args.max_pdf]
    log(f"財報附註：排隊 {waiting} 份，本次最多 {len(jobs)} 份")

    client = NoteClient()
    started = time.monotonic()
    done = failed_in_a_row = 0
    found: list[str] = []
    for code, period in jobs:
        if time.monotonic() - started > args.max_minutes * 60:
            log("時間到，其餘下次接著查")
            break
        if failed_in_a_row >= 5 or client.throttled >= 4:
            log("官方站連續失敗或限流，這次先停，下次接著查")
            break
        periods_map = docs[code].setdefault("periods", {})
        row = periods_map.setdefault(period, {})
        try:
            try:
                parsed, source, filename, complete = read_one(client, code, period)
            except Throttled as exc:
                log(f"[限流] {code} {period}：{exc}，停一下再試一次")
                client.slow_down()
                parsed, source, filename, complete = read_one(client, code, period)
            if filename:
                row["notesPdfFilename"] = filename
            for key in ("notesPdfError", "notesIxbrlError", "notesError"):
                row.pop(key, None)
            apply_disclosures(row, parsed, "C", source, complete=complete)
            note_face(row, parsed.face.get(period) if isinstance(parsed, NoteValues) else None)
            also = apply_history(periods_map, parsed, filename or "") if complete else []
            done += 1
            failed_in_a_row = 0
            if any(row.get(f"{key}Source") == "notes" for key in CONTRACT_FIELDS):
                found.append(f"{code} {period}" + (f"（連同 {'、'.join(also)}）" if also else ""))
        except Exception as exc:  # noqa: BLE001
            # 連線或官方站的問題下次再試，不會被當成「沒有揭露」
            failed_in_a_row = 0 if isinstance(exc, NoReport) else failed_in_a_row + 1
            if isinstance(exc, Throttled):
                client.slow_down()
            row["notesChecked"] = False
            row["notesCheckedAt"] = now_taipei().isoformat(timespec="seconds")
            row["notesStatus"] = "retry"
            row["notesError"] = str(exc)[:240]
            log(f"[附註待重試] {code} {period}: {exc}")

    log(f"附註查了 {done} 份，還有 {waiting - done} 份；這次有合約負債的：{'；'.join(found) or '沒有'}")

    if args.require_tsmc:
        from validate_operating import validate_tsmc
        validate_tsmc(docs.get("2330", {}), require_yoy=True)

    review_docs(docs)
    save_docs(codes, meta, docs)
    # Rebuild latest summary from the entire universe, not only touched codes.
    write_json(LATEST_OUT, build_latest(meta, load_docs(sorted(meta))), compact=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
