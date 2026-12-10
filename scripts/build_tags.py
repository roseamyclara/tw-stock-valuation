"""以「法說會重點」的新領域文字補充人工業務標籤。

輸入：
    docs/data/tags.json                    人工整理的業務標籤（不改動）
    docs/data/latest.json                  目前全市場個股清單（只收錄存在於此的代號）
    docs/data/research/captain/<代號>.json  欄位「新領域」「新領域摘要」
    docs/data/research/ryza/<代號>.json     欄位 expansion
    scripts/new_area_themes.json           新領域主題字典（canonical 名稱、正規表示式、排除詞、同義詞）

輸出：
    docs/data/tags_merged.json             合併後的業務標籤 {代號: [標籤, ...]}（人工標籤在前、去重）
    docs/data/tags_new_areas.json          各新領域主題命中的成員與來源片段（供人工抽查用）

輸出具決定性（代號與欄位排序固定），內容未變時不改寫檔案，避免每日更新產生無意義 commit。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from util import DATA_DIR, log, read_json

SCRIPT_DIR = Path(__file__).resolve().parent
THEMES_PATH = SCRIPT_DIR / "new_area_themes.json"
RESEARCH_DIR = DATA_DIR / "research"
CLAUSE_BREAK = re.compile(r"[。；;！？!?\n]")


def write_json_if_changed(path: Path, obj: Any, *, compact: bool = True) -> bool:
    """序列化後與舊檔逐字比對；內容未變就不寫入。回傳是否有寫入。"""
    kw: dict[str, Any] = {"ensure_ascii": False, "sort_keys": False}
    if compact:
        kw["separators"] = (",", ":")
    else:
        kw["indent"] = 2
    payload = json.dumps(obj, **kw) + ("\n" if not compact else "")
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == payload:
                return False
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)
    return True


def _load_research_texts(
    valid_codes: set[str], skip_rx: re.Pattern[str] | None
) -> dict[str, list[tuple[str, str]]]:
    """只讀取 captain 的「新領域」「新領域摘要」與 ryza 的 expansion。"""
    out: dict[str, list[tuple[str, str]]] = {}

    def accept(text: Any) -> str | None:
        if not isinstance(text, str):
            return None
        s = text.strip()
        if not s:
            return None
        if skip_rx and skip_rx.match(s):
            return None
        return s

    cap_dir = RESEARCH_DIR / "captain"
    if cap_dir.is_dir():
        for path in sorted(cap_dir.glob("*.json")):
            code = path.stem
            if code not in valid_codes:
                continue
            data = read_json(path, None)
            if not isinstance(data, dict):
                continue
            for field in ("新領域", "新領域摘要"):
                txt = accept(data.get(field))
                if txt:
                    out.setdefault(code, []).append((f"captain.{field}", txt))

    ryza_dir = RESEARCH_DIR / "ryza"
    if ryza_dir.is_dir():
        for path in sorted(ryza_dir.glob("*.json")):
            code = path.stem
            if code not in valid_codes:
                continue
            data = read_json(path, None)
            if not isinstance(data, dict):
                continue
            txt = accept(data.get("expansion"))
            if txt:
                out.setdefault(code, []).append(("ryza.expansion", txt))

    return out


def _mask_excludes(text: str, excludes: list[re.Pattern[str]]) -> str:
    """把排除詞區間替換成等長空白，避免誤中同時保留同段內其他有效命中。"""
    if not excludes:
        return text
    chars = list(text)
    for ex in excludes:
        for m in ex.finditer(text):
            for i in range(m.start(), m.end()):
                chars[i] = " "
    return "".join(chars)


def _is_negated(text: str, start: int, neg_rx: re.Pattern[str] | None) -> bool:
    """檢查命中前同一子句（最多往前 20 字）是否出現否定語氣。"""
    if not neg_rx:
        return False
    lo = max(0, start - 20)
    prefix = text[lo:start]
    # 只看同一個子句內（不跨句號／分號／換行）
    splits = CLAUSE_BREAK.split(prefix)
    clause_prefix = splits[-1] if splits else prefix
    return bool(neg_rx.search(clause_prefix))


def _snippet(text: str, start: int, end: int, radius: int = 32) -> str:
    s = max(0, start - radius)
    e = min(len(text), end + radius)
    body = re.sub(r"\s+", " ", text[s:e]).strip()
    if s > 0:
        body = "…" + body
    if e < len(text):
        body = body + "…"
    return body


def _match_theme(
    entries: list[tuple[str, str]],
    patterns: list[re.Pattern[str]],
    excludes: list[re.Pattern[str]],
    neg_rx: re.Pattern[str] | None,
) -> dict[str, str] | None:
    """回傳第一筆有效命中的來源與片段；無有效命中回 None。"""
    for src, txt in entries:
        masked = _mask_excludes(txt, excludes)
        for pat in patterns:
            for m in pat.finditer(masked):
                if _is_negated(txt, m.start(), neg_rx):
                    continue
                return {
                    "source": src,
                    "match": txt[m.start():m.end()],
                    "snippet": _snippet(txt, m.start(), m.end()),
                }
    return None


def main() -> int:
    rows = read_json(DATA_DIR / "latest.json", [])
    if not rows:
        log("缺少 latest.json，跳過業務標籤合併")
        return 0

    meta = {r["c"]: r.get("n", "") for r in rows if r.get("c")}
    valid_codes = set(meta)
    manual_tags: dict[str, list[str]] = read_json(DATA_DIR / "tags.json", {}) or {}
    cfg = read_json(THEMES_PATH, None)
    if not cfg or not cfg.get("themes"):
        log(f"缺少或無法讀取主題字典 {THEMES_PATH}")
        return 1

    skip_prefixes = [p for p in cfg.get("skip_prefixes") or [] if p]
    skip_rx = re.compile(r"^(?:" + "|".join(re.escape(p) for p in skip_prefixes) + ")") if skip_prefixes else None
    neg_pat = cfg.get("negation_before") or ""
    neg_rx = re.compile(neg_pat) if neg_pat else None

    alias_to_canonical: dict[str, str] = {}
    compiled_themes: list[dict[str, Any]] = []
    for item in cfg["themes"]:
        tag = item["tag"]
        for alias in item.get("aliases") or []:
            alias_to_canonical[alias] = tag
        compiled_themes.append({
            "tag": tag,
            "patterns": [re.compile(p, re.IGNORECASE) for p in item.get("patterns") or []],
            "excludes": [re.compile(p, re.IGNORECASE) for p in item.get("exclude") or []],
        })

    research = _load_research_texts(valid_codes, skip_rx)
    log(f"載入人工標籤 {len(manual_tags)} 檔、有效新領域文字 {len(research)} 檔、主題 {len(compiled_themes)} 個")

    # 1. 先從人工標籤正規化同義詞（只收錄存在於 latest.json 的代號）
    merged: dict[str, list[str]] = {}
    for code in sorted(valid_codes):
        raw = manual_tags.get(code) or []
        normed: list[str] = []
        seen: set[str] = set()
        for t in raw:
            canon = alias_to_canonical.get(t, t)
            if canon not in seen:
                normed.append(canon)
                seen.add(canon)
        if normed:
            merged[code] = normed

    # 2. 從法說會重點的新領域文字辨識主題並附加（人工標籤在前、去重）
    theme_records: dict[str, list[dict[str, Any]]] = {t["tag"]: [] for t in compiled_themes}
    added_pairs = 0
    for code in sorted(research):
        entries = research[code]
        cur = merged.get(code, [])
        seen = set(cur)
        for theme in compiled_themes:
            hit = _match_theme(entries, theme["patterns"], theme["excludes"], neg_rx)
            if not hit:
                continue
            tag = theme["tag"]
            is_new = tag not in seen
            if is_new:
                cur.append(tag)
                seen.add(tag)
                added_pairs += 1
            theme_records[tag].append({
                "code": code,
                "name": meta.get(code, ""),
                "added": is_new,
                "source": hit["source"],
                "match": hit["match"],
                "snippet": hit["snippet"],
            })
        if cur:
            merged[code] = cur

    # 依代號排序確保輸出決定性
    merged_sorted = {c: merged[c] for c in sorted(merged)}

    new_areas_out: dict[str, Any] = {
        "themes": {},
    }
    for theme in compiled_themes:
        tag = theme["tag"]
        members = theme_records[tag]
        new_areas_out["themes"][tag] = {
            "count": len(members),
            "addedCount": sum(1 for m in members if m["added"]),
            "members": members,
        }

    w1 = write_json_if_changed(DATA_DIR / "tags_merged.json", merged_sorted, compact=True)
    w2 = write_json_if_changed(DATA_DIR / "tags_new_areas.json", new_areas_out, compact=False)
    log(
        f"合併完成：{len(merged_sorted)} 檔（新增標籤連結 {added_pairs} 筆）；"
        f"tags_merged.json {'已更新' if w1 else '未變更'}、"
        f"tags_new_areas.json {'已更新' if w2 else '未變更'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
