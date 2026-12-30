"""由 docs/data/relations/ 的官方持股資料算出集團、入股、共同人物標籤。規則說明見 relations.py 開頭。"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from relations import (
    CORP, FUND, FUNDS_PATH, GROUPS_PATH, GROUP_MIN, PERSON_MIN, REL_DIR, STAKE_FIN_MIN, STAKE_MIN,
    STAKE_SEAT_MIN, VC, is_corp, is_fund, key, nfkc, write,
)
from util import DATA_DIR, log, read_json

SELF = {"本公司", "母公司", "本集團", "公司", "合併公司", "本行", "本銀行"}
FIN = re.compile("金融|證券|保險|銀行|金控")
SEAT = re.compile("[CDS]")
PLACE = re.compile("^(?:台灣|香港|中國|大陸|美國|日本|新加坡|越南|泰國|馬來西亞|印尼|上海|蘇州|昆山|東莞|深圳|廣州|北京|薩摩亞|開曼|模里西斯|註.*|BVI|HK|USA?|SAMOA|CAYMAN|TAIWAN|CHINA|[0-9]+)$")


BRANCH = re.compile(r"\((?!股\)|有\))[^()]+\)\s*(?:股份|科技|貿易|電子|實業)*有限公司")      # 「華擎科技(深圳)有限公司」是別的公司，不是華擎


class Rel:
    """讀入資料並把每個股東名稱對到上市櫃公司（或它持股過半的子公司）。"""

    def __init__(self, data: dict[str, Any], groups: dict[str, Any]):
        self.names, self.ins, self.inv, self.hold = (data[k] for k in ("names", "insiders", "investees", "holders"))
        self.groups = groups
        self.short = {c: v[0] for c, v in self.names.items()}
        self.fin = {c for c, v in self.names.items() if FIN.search(v[3])}
        self.code: dict[str, str] = {}
        for c, v in self.names.items():
            if v[1]:
                self.code[key(v[1])] = c
        for alias, c in (groups.get("aliases") or {}).items():
            self.code[key(alias)] = c
        self.by_short = {key(v[0]): c for c, v in self.names.items()}
        self.sub = self._subsidiaries()
        self.owner = lambda n: self.code.get(key(n)) or self.sub.get(key(n))
        self.edges = self._edges()

    # -------------------------------------------------- 子公司歸屬
    def _resolve_self(self, p: str, a: str) -> str | None:
        k = key(a)
        if a in SELF or not a or k == key(self.names[p][1]) or k == key(self.names[p][0]):
            return p
        return self.code.get(k)

    def _nicknames(self, p: str) -> dict[str, str]:
        """p 的財報裡，哪些簡稱指的是另一家上市櫃公司（和碩財報裡的「華擎」）：那家自己會申報，不能當成 p 的未上市子公司。"""
        listed = {t for _, b, *_ in self.inv[p]["rows"] if not BRANCH.search(nfkc(b)) and (t := self.code.get(key(b))) and t != p}
        out: dict[str, str] = {}
        for _, b, *_ in self.inv[p]["rows"]:
            k = key(b)
            hit = {t for t in listed if len(k) >= 2 and (key(self.names[t][0]).startswith(k) or key(self.names[t][1]).startswith(k))}
            if len(hit) == 1:
                out[k] = hit.pop()
        return out

    def _is_self(self, p: str, a: str) -> bool:
        k, me = key(a), self.names[p]
        return self._resolve_self(p, a) == p or (k.startswith(key(me[0])) and key(me[1]).startswith(k))       # 仁寶電腦＝仁寶電腦工業

    def _total(self, p: str, rows: list[tuple[str, float]]) -> float:
        """同一份財報對同一家被投資公司的持股合計。「合併子公司」和「被投資公司」兩張表會把同一筆各列一次，
        而且寫法不同（一張寫公司全名、一張寫「本公司」或簡稱），同一個投資方只能算一次。"""
        got: dict[str, float] = {}
        mine: set[float] = set()
        for a, pct in rows:
            k = "" if self._is_self(p, a) else key(a)
            if not k:
                mine.add(pct)
            if k:
                k = next((x for x, v in got.items() if x and (x.startswith(k) or k.startswith(x)) and abs(v - pct) <= max(0.3, v * 0.03)), k)
            got[k] = max(got.get(k, 0.0), pct)
        subs = sum(v for k, v in got.items() if k)
        if len(mine) > 1 and abs(max(mine) - min(mine) - subs) <= 0.3:      # 一張表寫集團合計，另一張分開列各投資方
            return max(mine)
        return sum(got.values())

    def _subsidiaries(self) -> dict[str, str]:
        cand: dict[str, dict[str, float]] = defaultdict(dict)
        self.chain: dict[str, dict[str, str]] = {}
        self.alias: dict[str, dict[str, str]] = {}
        for p, d in self.inv.items():
            if p not in self.names:
                continue
            lots: dict[str, list[tuple[str, float]]] = defaultdict(list)
            ctrl: set[str] = set()          # 列在「合併子公司」表的
            listed = self.alias[p] = self._nicknames(p)
            parent: dict[str, tuple[float, str]] = {}
            nick: dict[str, str] = {}       # 「雲川興業股份有限公司(雲川,台灣)」：同一份財報裡會只寫簡稱
            for a, b, pct, *sub in d["rows"]:
                kb = key(b)
                if not kb or kb in self.code or kb in listed:
                    continue
                lots[kb].append((a, pct))
                if sub:
                    ctrl.add(kb)
                for m in re.findall(r"\(([^()]+)\)", nfkc(b)):
                    k2 = key(re.split("[,、:;]", re.sub("^(?:以下)?簡稱|^原名", "", m))[0])
                    if len(k2) >= 2 and k2 not in self.by_short and k2 not in self.code and not PLACE.search(k2):
                        nick[k2] = kb if nick.get(k2, kb) == kb else ""
                if kb not in parent or pct > parent[kb][0]:
                    parent[kb] = (pct, a)
            held = defaultdict(float, {kb: self._total(p, v) for kb, v in lots.items()})
            own: dict[str, str] = {}
            for kb in parent:
                cur, seen = kb, set()
                while cur and cur not in seen:
                    seen.add(cur)
                    if held[cur] < 50 and cur not in ctrl:
                        break
                    a = parent[cur][1]
                    top = self._resolve_self(p, a)
                    if top:
                        own[kb] = top
                        cand[kb][top] = max(cand[kb].get(top, 0), held[kb])
                        break
                    ka = key(a)
                    cur = ka if ka in parent else nick.get(ka, "")
            own.update({k2: own[kb] for k2, kb in nick.items() if kb in own and k2 not in own})
            self.chain[p] = own
        return {k: next(iter(v)) for k, v in cand.items() if len(v) == 1 and len(k) >= 2}

    def _investor(self, p: str, a: str) -> str | None:
        """財報裡的投資方是哪家上市櫃公司；「本公司、甲及乙」這種合併寫法也算本公司。"""
        k, own = key(a), self.chain[p]
        hit = self._resolve_self(p, a) or self.alias[p].get(k) or own.get(k)
        if hit:
            return hit
        if self._is_self(p, a):
            return p
        if k in self.by_short:
            return self.by_short[k]
        near = {v for n, v in own.items() if len(k) >= 2 and n.startswith(k)}
        return near.pop() if len(near) == 1 else None

    def _joint(self, p: str, a: str) -> bool:
        parts = [x for x in re.split("[、/,及與]", re.sub("等?(?:子公司|公司)?$", "", a)) if x]
        who = [self._investor(p, x) for x in parts]
        return len(parts) > 1 and p in who and all(w in (p, None) for w in who)

    # -------------------------------------------------- 入股
    def _edges(self) -> dict[tuple[str, str], dict[str, Any]]:
        e: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"ix": 0.0, "ins": 0.0, "top": 0.0, "seat": 0, "chair": False, "via": set()})
        for p, d in self.inv.items():
            if p not in self.names:
                continue
            lots: dict[str, list[tuple[str, float]]] = defaultdict(list)
            for a, b, pct, *_ in d["rows"]:
                t = None if BRANCH.search(nfkc(b)) and "開曼" not in b else self.code.get(key(b))
                if not t:
                    continue
                i = self._investor(p, a)
                if i is None and t != p and pct < 100 and self._joint(p, a):
                    x = e[(p, t)]
                    x["joint"], x["period"] = max(x.get("joint", 0), pct), d["period"]
                    x["via"].add(a)
                    continue
                if i != p or t == p:     # 上層公司的財報也會列子公司的投資；算在真正出手的那家頭上
                    continue
                x = e[(i, t)]
                lots[t].append((a, pct))
                x["period"] = d["period"]
                if not self._is_self(p, a):
                    x["via"].add(a)
            for t, v in lots.items():
                e[(p, t)]["ix"] = self._total(p, v)
        for t, rows in self.ins["stocks"].items():
            for name, role, pct, reps, chair in rows:
                i = self.owner(name)
                if not i or i == t:
                    continue
                x = e[(i, t)]
                x["ins"] += pct or 0
                if SEAT.search(role):
                    x["seat"] += max(1, len(reps))
                x["chair"] |= "C" in role
        for t, d in self.hold["stocks"].items():
            for name, pct in d["rows"]:
                i = None if is_fund(name) else self.owner(name)
                if i and i != t:
                    e[(i, t)]["top"] += pct
                    e[(i, t)]["date"] = d["date"]
        for x in e.values():
            x["ix"] = max(x["ix"], x.get("joint", 0))
            other = max(x["ins"], x["top"])
            x["pct"] = round(min(100.0, x["ix"] if x["ix"] >= other * 0.7 else other), 2)
        return dict(e)

    def is_stake(self, i: str, t: str) -> bool:
        x = self.edges.get((i, t))
        if not x:
            return False
        if i in self.fin:
            return x["pct"] >= STAKE_FIN_MIN
        return x["pct"] >= STAKE_MIN or (x["seat"] > 0 and x["pct"] >= STAKE_SEAT_MIN)

    def source(self, i: str, t: str) -> str:
        x = self.edges[(i, t)]
        s = []
        if x["ix"] and x["pct"] == round(min(100.0, x["ix"]), 2):
            s.append(f"{self.short[i]} {period_text(x['period'])}財報")
        elif x["ins"] >= x["top"] and x["ins"]:
            s.append(f"董監持股申報 {self.ins['asOf']}")
        elif x["top"]:
            s.append(f"{self.short[t]} 年報前十大股東" + (f" {x['date']}" if x.get("date") else ""))
        if x["seat"] and not any("董監" in y for y in s):
            s.append(f"董監持股申報 {self.ins['asOf']}")
        return "、".join(s)

    # -------------------------------------------------- 集團
    def holders_of(self, t: str) -> dict[str, dict[str, Any]]:
        """t 的股東（以正規化名稱為鍵；上市櫃公司與其子公司合併成一個）。"""
        out: dict[str, dict[str, Any]] = {}
        for name, role, pct, reps, chair in self.ins["stocks"].get(t, []):
            c = self.owner(name)
            k = c or key(name)
            if c == t:
                continue
            x = out.setdefault(k, {"n": self.short[c] if c else name, "pct": 0.0, "seat": 0, "chair": False, "reps": set(), "code": c, "src": "ins"})
            if not c:
                x["pct"] = max(x["pct"], pct or 0)
            x["seat"] += max(1, len(reps)) if SEAT.search(role) else 0
            x["chair"] |= "C" in role
            x["reps"].update(reps)
        d = self.hold["stocks"].get(t)
        for name, pct in (d or {}).get("rows", []):
            c = None if is_fund(name) else self.owner(name)
            k = c or key(name)
            if c == t:
                continue
            x = out.setdefault(k, {"n": self.short[c] if c else name, "pct": 0.0, "seat": 0, "chair": False, "reps": set(), "code": c, "src": "top"})
            if not c and pct > x["pct"]:
                x["pct"], x["src"] = pct, "top"
        for (i, tt), x in self.by_target.get(t, {}).items():
            y = out.setdefault(i, {"n": self.short[i], "pct": 0.0, "seat": x["seat"], "chair": x["chair"], "reps": set(), "code": i, "src": "edge"})
            y["pct"] = x["pct"]
        return out

    def prepare(self) -> None:
        self.by_target: dict[str, dict] = defaultdict(dict)
        for (i, t), x in self.edges.items():
            self.by_target[t][(i, t)] = x
        self.holders = {t: self.holders_of(t) for t in self.names}
        self.chairs = {}
        for t, rows in self.ins["stocks"].items():
            for name, role, pct, reps, chair in rows:
                if "C" in role:
                    self.chairs[t] = chair or (name if not is_corp(name) else "")

    def group_members(self) -> dict[str, dict[str, dict[str, Any]]]:
        """{集團名稱: {代號: {pct, parts, seat, why}}}"""
        out: dict[str, dict[str, dict[str, Any]]] = {}
        cores = {c: g["name"] for g in self.groups["groups"] for c in g["core"]}
        for g in self.groups["groups"]:
            ents = {key(n) for n in g.get("entities") or []}
            leaders = set(g.get("leaders") or [])
            mem: dict[str, dict[str, Any]] = {c: {"core": True} for c in g["core"] if c in self.names}
            skip = set(g.get("exclude") or [])
            changed = True
            while changed:
                changed = False
                for t in self.names:
                    if t in mem or t in skip or t in cores:   # 別的集團的核心公司不併進來，只留入股標籤
                        continue
                    hit = self._group_hit(t, set(mem), ents, leaders)
                    if hit:
                        mem[t] = hit
                        changed = True
            for c in list(mem):
                if mem[c].get("core"):
                    hit = self._group_hit(c, set(mem) - {c}, ents, leaders)
                    mem[c] = {**(hit or {"parts": [], "pct": 0, "seat": 0}), "core": True}
            for m in g.get("media") or []:      # 持股未達門檻，但有報導指明是集團成員：另外標示
                if m["code"] in self.names and m["code"] not in mem:
                    mem[m["code"]] = {**(self._group_hit(m["code"], set(mem), ents, leaders, loose=True) or {"parts": [], "pct": 0, "seat": 0}), "media": m}
            out[g["name"]] = mem
        return out

    def _group_hit(self, t: str, mem: set[str], ents: set[str], leaders: set[str], loose: bool = False) -> dict[str, Any] | None:
        parts, srcs, seat, chair = [], set(), 0, False
        for k, x in self.holders[t].items():
            if k in ents or x["code"] in mem:
                if x["code"] in self.fin and x["pct"] < STAKE_FIN_MIN and t not in self.fin:
                    continue
                parts.append([x["n"], x["pct"]])
                srcs.add(x["src"] if not x["code"] or (x["code"], t) not in self.edges else self.source(x["code"], t))
                seat += x["seat"]
                chair |= x["chair"]
        lead = self.chairs.get(t) in leaders if leaders else False
        tot = round(sum(p for _, p in parts), 2)
        lead = lead and bool(parts)     # 只憑董事長同名不算，集團至少要有持股或席次
        if tot >= GROUP_MIN or (tot >= STAKE_MIN and chair) or lead or loose:
            return {"pct": min(tot, 100.0), "parts": sorted(parts, key=lambda p: -p[1]), "seat": seat, "chair": chair, "srcs": srcs,
                    "lead": self.chairs.get(t) if lead else ""}
        return None

    # -------------------------------------------------- 人物
    def person_roles(self) -> dict[str, dict[str, dict[str, Any]]]:
        """{姓名: {代號: {role, pct, via}}}：董事長，或直接、透過持股過半的公司持有 5% 以上。專業經理人（只當總經理）不算。"""
        out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

        def put(n: str, t: str, **kw: Any) -> None:
            n = re.sub(r"\s", "", n)
            if not re.fullmatch(r"[㐀-鿿]{2,4}", n) or is_fund(n) or re.search(r"[院部署局府處會]$", n):   # 政府機關不是人
                return
            x = out[n].setdefault(t, {"roles": [], "pct": 0.0, "via": ""})
            if kw.get("role") and kw["role"] not in x["roles"]:
                x["roles"].append(kw["role"])
            if (kw.get("pct") or 0) > x["pct"]:
                x["pct"], x["via"], x["src"] = kw["pct"], kw.get("via", ""), kw.get("src", "")

        ctrl: dict[str, list[tuple[str, float, str]]] = defaultdict(list)
        for corp, (rep, rows) in self.hold["corpOwners"].items():
            for n, pct in rows:
                if pct >= 50 and not is_corp(n):
                    ctrl[key(corp)].append((n, pct, rep))
        for t, rows in self.ins["stocks"].items():
            if t in self.chairs and self.chairs[t]:
                put(self.chairs[t], t, role="董事長")
            for name, role, pct, reps, chair in rows:
                if not is_corp(name):
                    if (pct or 0) >= PERSON_MIN:
                        put(name, t, pct=pct, src=f"董監持股申報 {self.ins['asOf']}")
                else:
                    for n, own, rep in ctrl.get(key(name), []):
                        if (pct or 0) >= PERSON_MIN:
                            put(n, t, pct=pct, via=name, src=f"董監持股申報 {self.ins['asOf']}")
        for t, d in self.hold["stocks"].items():
            src = f"{self.short[t]} 年報前十大股東" + (f" {d['date']}" if d["date"] else "")
            for name, pct in d["rows"]:
                if is_corp(name):
                    for n, own, rep in ctrl.get(key(name), []):
                        if pct >= PERSON_MIN:
                            put(n, t, pct=pct, via=name, src=src)
                elif pct >= PERSON_MIN:
                    put(name, t, pct=pct, src=src)
        return {n: v for n, v in out.items() if len(v) > 1}

    def linked(self, a: str, b: str, group_of: dict[str, set[str]]) -> str:
        """同名的兩家公司有沒有官方可查的關聯。"""
        if group_of.get(a, set()) & group_of.get(b, set()):
            return "同一集團"
        for i, t in ((a, b), (b, a)):
            x = self.edges.get((i, t))
            if x and x["pct"] >= 1:
                return f"{self.short[i]}持有{self.short[t]} {x['pct']:g}%"
        ha, hb = self.holders[a], self.holders[b]
        for k in ha.keys() & hb.keys():
            n = ha[k]["n"]
            if not ha[k]["code"] and is_corp(n) and not is_fund(n) and not VC.search(nfkc(n)):
                return f"共同法人股東 {n}"
            if ha[k]["code"] and ha[k]["code"] not in self.fin and min(ha[k]["pct"], hb[k]["pct"]) >= 1:
                return f"共同法人股東 {n}"
        return ""


def period_text(p: str) -> str:
    m = re.fullmatch(r"(\d{4})Q([1-4])", p)
    return f"{m[1]} 年第 {m[2]} 季" if m else p


def load() -> Rel:
    data = {k: read_json(REL_DIR / f"{k}.json", {}) for k in ("names", "insiders", "investees", "holders")}
    r = Rel(data, read_json(GROUPS_PATH, {"groups": []}))
    r.prepare()
    return r


# ------------------------------------------------------------------ 輸出

NOT_OWNER = re.compile(r"銀行|保險|證券|人壽|票券|委員會|財團法人|基金會|協會|大學")      # 理財或公益性質，不當成背後的股東


def show(n: str) -> str:
    """說明文字用的公司名：去掉國別與公司型態，英文字之間補空格。"""
    n = re.sub(r"^(?:英屬)?(?:維京群島|開曼群島|蓋曼群島|百慕達|薩摩亞|新加坡|香港|馬來西亞|塞席爾|模里西斯|安圭拉|美國|日本|荷蘭|澳大利亞|澳洲)商", "", n)
    n = re.sub(r"股份有限公司|有限公司|\((?:股|有)\)(?:公司|$)", "", n) or n
    n = re.sub(r"(?<=[一-鿿]{4})股(?:份(?:有限?)?)?$", "", n)
    return re.sub(r"(?<=[a-z.,])(?=[A-Z])", " ", n).strip()


def pct_text(p: float) -> str:
    return f"{p:g}%"


def group_rows(r: Rel, members: dict[str, dict[str, dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    src_of = {g["name"]: g["source"] for g in r.groups["groups"]}
    core_names = {g["name"]: "、".join(r.short[c] for c in g["core"]) for g in r.groups["groups"]}
    for name, mem in members.items():
        if len(mem) < 2:        # 只有一家上市櫃公司，沒有可以互相對照的成員
            continue
        for c, m in mem.items():
            names = {"ins": f"董監持股申報 {r.ins['asOf']}", "top": f"{r.short[c]} 年報前十大股東" + (f" {(r.hold['stocks'].get(c) or {}).get('date')}" if (r.hold["stocks"].get(c) or {}).get("date") else "")}
            parts = [p for p in m["parts"] if p[1] > 0]
            text = "、".join(f"{show(n)} {pct_text(p)}" for n, p in parts[:3])
            if m.get("core"):
                d = f"{name}的核心公司，集團內共 {len(mem)} 家上市櫃及興櫃公司"
            else:
                d = f"集團持股合計 {pct_text(m['pct'])}（{text}{'等' if len(parts) > 3 else ''}）" if parts else f"集團派任董監事 {m['seat']} 席"
                if m.get("chair"):
                    d += "，董事長由集團派任"
                elif m.get("lead"):
                    d += f"，董事長 {m['lead']} 也主持集團核心公司（{core_names[name]}）"
            if m.get("media"):
                x = m["media"]
                own = f"；官方申報查得到的集團持股合計 {pct_text(m['pct'])}" if m["pct"] else ""
                out[c].append({"t": name, "k": "g", "m": 1, "d": f"媒體報導：{x['text']}{own}", "s": x["source"][0], "u": x["source"][1]})
                continue
            srcs = sorted({x for s in m.get("srcs", ()) for x in names.get(s, s).split("、")}) if not m.get("core") else []
            out[c].append({"t": name, "k": "g", "d": d, "s": "；".join(filter(None, ["、".join(srcs[:4]), f"集團名稱：{src_of[name][0]}"])), "u": src_of[name][1]})
    return out


def stake_rows(r: Rel) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[float, str]]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    down: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for (i, t), x in sorted(r.edges.items(), key=lambda e: -e[1]["pct"]):
        if not r.is_stake(i, t):
            continue
        d = f"{r.short[i]}持有 {pct_text(x['pct'])}"
        if x["via"]:
            d += "（含子公司）"
        if x["seat"]:
            d += f"，派任董監事 {x['seat']} 席" + ("，含董事長" if x["chair"] else "")
        out[t].append({"t": f"{r.short[i]}入股", "k": "s", "d": d, "s": r.source(i, t)})
        down[i].append((x["pct"], r.short[t]))
    return out, down


def shared_rows(r: Rel, group_of: dict[str, set[str]]) -> dict[str, list[dict[str, Any]]]:
    """同一家未上市公司在兩檔以上各持有 5% 以上：兩檔都標「○○入股」。只出現在一檔的未上市股東不標，那多半是經營者自己的投資公司。"""
    own: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for t, hs in r.holders.items():
        for k, x in hs.items():
            n = nfkc(x["n"])
            if x["code"] or not CORP.search(n) or is_fund(n) or NOT_OWNER.search(n):
                continue
            if x["pct"] >= (GROUP_MIN if VC.search(n) else STAKE_MIN):
                own[k][t] = x
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in own.values():
        if len(v) < 2 or set.intersection(*(group_of.get(t, set()) for t in v)):    # 同一集團的已經有集團標籤
            continue
        order = sorted(v, key=lambda t: -v[t]["pct"])
        n = show(min((x["n"] for x in v.values()), key=lambda n: (nfkc(n).upper() == nfkc(n), n)))   # 各家申報的大小寫不同時，用同一種寫法
        for t, x in v.items():
            others = "、".join(f"{r.short[o]} {pct_text(v[o]['pct'])}" for o in order if o != t)
            seat = f"，派任董監事 {x['seat']} 席" + ("，含董事長" if x["chair"] else "") if x["seat"] else ""
            date = (r.hold["stocks"].get(t) or {}).get("date")
            src = f"董監持股申報 {r.ins['asOf']}" if x["src"] == "ins" else f"{r.short[t]} 年報前十大股東" + (f" {date}" if date else "")
            out[t].append({"t": f"{n}入股", "k": "s", "d": f"{n}（未上市）持有 {pct_text(x['pct'])}{seat}，也持有{others}", "s": src})
    return out


def fund_rows(r: Rel, funds: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """國發基金、台杉各號水牛基金：直接投資的公司都標，沒有持股門檻。
    list 是基金自己公布的完整名單；董監持股申報比名單新，出現就標。沒有完整名單的基金才另外看年報前十大股東。"""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in funds:
        ks, got = {key(n) for n in f["match"]}, {}
        if "list" not in f:
            for t, d in r.hold["stocks"].items():
                for n, pct in d["rows"]:
                    if key(n) in ks:
                        got[t] = (pct, d.get("date") or "2026 年", [f"{r.short[t]} 年報前十大股東"])
            for h in f.get("held") or []:
                if h["code"] not in got or h["asOf"] > got[h["code"]][1]:     # 兩個來源都有時，用日期比較新的
                    got[h["code"]] = (h["pct"], h["asOf"], h["source"])
        seats: dict[str, int] = {}
        for t, rows in r.ins["stocks"].items():
            for n, role, pct, reps, chair in rows:
                if key(n) in ks:
                    seats[t] = max(1, len(reps)) if SEAT.search(role) else 0
                    got[t] = (pct, r.ins["asOf"], [f"董監持股申報 {r.ins['asOf']}"])
        for t, pct in (f.get("list") or {}).items():
            got[t] = (pct, f["asOf"], f["source"])
        for t, (pct, date, src) in got.items():
            if t not in r.names:
                continue
            d = f"{f['name']}直接持有 {pct_text(pct)}（{date}）" + (f"，派任董監事 {seats[t]} 席" if seats.get(t) else "")
            out[t].append({"t": f["tag"], "k": "f", "d": d, "s": src[0], **({"u": src[1]} if len(src) > 1 else {})})
        for h in f.get("claimed") or []:
            if h["code"] not in got and h["code"] in r.names:
                out[h["code"]].append({"t": f"{f['tag']}（公司自述）", "k": "f", "m": 1, "d": f"{h['text']}。{f['name']}公布的直接投資名單（{f['asOf']}）沒有這家，持股比例查不到", "s": h["source"][0], **({"u": h["source"][1]} if len(h["source"]) > 1 else {})})
        for h in f.get("past") or []:
            if h["code"] not in got and h["code"] in r.names:
                out[h["code"]].append({"t": f"{f['tag']}（曾投資）", "k": "f", "m": 1, "d": f"{f['name']}：{h['text']}。現在是否還持有查不到", "s": h["source"][0], "u": h["source"][1]})
    return out


def person_rows(r: Rel, group_of: dict[str, set[str]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    pending: list[dict[str, Any]] = []
    known = {p["name"]: p for p in r.groups.get("persons") or []}
    roles = r.person_roles()
    for n in sorted(set(roles) | set(known)):
        v = roles.get(n, {})
        k = known.get(n, {})
        # 有官方關聯的公司連成一群；人工查證過同一人的（persons）也連在一起
        left, comps = set(v), []
        same = set(k.get("codes") or [])
        while left:
            c, q = set(), [left.pop()]
            while q:
                a = q.pop()
                c.add(a)
                near = {b for b in left if (a in same and b in same) or r.linked(a, b, group_of)}
                left -= near
                q += near
            comps.append(c)
        diff = set(k.get("different") or [])
        media = {m["code"]: m for m in k.get("media") or []}
        for c in comps:
            codes = (c | (set(media) if c & same else set())) - diff
            if len(codes) < 2:
                continue
            def say(t: str) -> str:
                if t in media and t not in v:
                    return f"{r.short[t]}（{media[t]['text']}）"
                x = v[t]
                s = x["roles"][:1]
                if x["pct"]:
                    s.append((f"透過{show(x['via'])}" if x["via"] else "") + f"持股 {pct_text(x['pct'])}")
                return f"{r.short[t]}（{'、'.join(s)}）"
            order = sorted(codes, key=lambda t: (t in media and t not in v, t))
            for t in codes:
                others = [o for o in order if o != t]
                m = media.get(t) if t not in v else None
                d = f"{n}：{say(t)}，另有{'、'.join(say(o) for o in others[:6])}" + (f"等 {len(others)} 家" if len(others) > 6 else "")
                x = v.get(t) or {}
                s = m["source"][0] if m else "、".join(filter(None, [f"董監持股申報 {r.ins['asOf']}" if x["roles"] else "", x.get("src", "")]))
                s = "、".join(dict.fromkeys(s.split("、")))
                row = {"t": n, "k": "p", "d": d, "s": s}
                if m:
                    row["m"], row["u"] = 1, m["source"][1]
                elif k.get("source") and t in same:
                    row["s"] += f"；同一人佐證：{k['source'][0]}"
                    row["u"] = k["source"][1]
                out[t].append(row)
        rest = [c for c in comps if not c <= diff]
        if len(rest) > 1:
            pending.append({"name": n, "groups": sorted([f"{t} {r.short[t]}" for t in sorted(c)] for c in rest)})
    return out, pending


def main() -> int:
    r = load()
    valid = {x["c"] for x in read_json(DATA_DIR / "latest.json", [])}
    members = r.group_members()
    group_of: dict[str, set[str]] = defaultdict(set)
    for name, mem in members.items():
        for c in mem:
            group_of[c].add(name)
    g, (s, down) = group_rows(r, members), stake_rows(r)
    for c, rows in shared_rows(r, group_of).items():
        s[c].extend(rows)
    p, pending = person_rows(r, group_of)
    fd = fund_rows(r, read_json(FUNDS_PATH, {"funds": []})["funds"])
    tags: dict[str, list[dict[str, Any]]] = {}
    links: dict[str, list[dict[str, Any]]] = {}
    for c in sorted(valid):
        rows = g.get(c, []) + fd.get(c, []) + s.get(c, []) + p.get(c, [])
        if rows:
            tags[c] = [{k: x[k] for k in ("t", "k", "m", "d") if k in x} for x in rows]
        extra = []
        if down.get(c):
            v = sorted(down[c], key=lambda x: -x[0])
            extra.append({"t": "轉投資", "k": "d", "d": "入股的上市櫃及興櫃公司：" + "、".join(f"{n} {pct_text(q)}" for q, n in v), "s": "各被投資公司的個股頁列有來源"})
        if rows or extra:
            links[c] = rows + extra
    period = sorted({d["period"] for d in r.inv.values()})
    as_of = {"insiders": r.ins["asOf"], "reports": period, "holders": "2026 年股東會年報"}
    write(DATA_DIR / "relation_tags.json", {"asOf": as_of, "stocks": tags})
    write(REL_DIR / "links.json", {"asOf": as_of, "stocks": links})
    write(REL_DIR / "unconfirmed.json", pending)
    n = lambda d: sum(1 for c in d if c in valid)
    log(f"標籤：{len(tags)} 檔有、{len(valid) - len(tags)} 檔沒有；集團 {n(g)}、入股 {n(s)}、人物 {n(p)}、基金 {n(fd)}；同名未確認 {len(pending)} 位")
    return 0
