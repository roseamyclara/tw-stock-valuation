"""集團／入股／人物標籤的離線測試：python -m unittest test_relations"""
import unittest

import relations as R
import relations_build as B


def rel(stocks=None, inv=None, hold=None, owners=None, groups=None, names=None):
    names = names or {
        "1": ["甲", "甲股份有限公司", "listed", "其他"], "2": ["乙", "乙科技股份有限公司", "otc", "其他"],
        "3": ["丙", "丙生技股份有限公司", "esb", "其他"], "4": ["丁銀", "丁商業銀行股份有限公司", "listed", "金融保險業"],
        "5": ["戊", "戊電子股份有限公司", "listed", "其他"]}
    data = {"names": names, "insiders": {"asOf": "2026-11", "stocks": stocks or {}}, "investees": inv or {},
            "holders": {"stocks": hold or {}, "corpOwners": owners or {}}}
    r = B.Rel(data, groups or {"groups": []})
    r.prepare()
    return r


class Names(unittest.TestCase):
    def test_same_company(self):
        for a, b in (("臺灣水泥股份有限公司", "台灣水泥(股)公司"), ("潤泰全球股份有限公司(潤泰全球)", "潤泰全球"),
                     ("匯弘投資股份有限公司代表人:尹衍樑", "匯弘投資股份有限公司"), ("Ｂｅｌｉｔｅ　Ｂｉｏ，Ｉｎｃ", "Belite Bio, Inc.")):
            self.assertEqual(R.key(a), R.key(b))

    def test_different_company(self):
        self.assertNotEqual(R.key("中鋼構股份有限公司"), R.key("中鋼股份有限公司"))


class Holders(unittest.TestCase):
    HEAD = [["姓名", "本人持有股份", "", "利用他人名義", "關係"], ["", "股數", "持股比率", "", ""]]

    def rows(self, body):
        return R.holder_rows({"kind": "F17", "d": [{"t": [self.HEAD + body], "x": "115 年 4 月 28 日"}]}, None)

    def test_reads_pct_and_skips_representative(self):
        got, date = self.rows([["甲投資股份有限公司", "1,000", "10.00", "0", ""], ["甲投資股份有限公司代表人:王一", "0", "0", "0", ""],
                               ["李二", "500", "5.00%", "0", ""], ["張三", "200", "2.00", "0", ""]])
        self.assertEqual(got, [["甲投資股份有限公司", 10.0], ["李二", 5.0], ["張三", 2.0]])
        self.assertEqual(date, "2026-04-28")

    def test_cut_off_names(self):
        got, _ = self.rows([["甲乙公司(", "1,000", "10.00", "", ""], ["股份有限公司", "500", "5.00", "", ""], ["張三", "200", "2.00", "", ""]])
        self.assertEqual([n for n, _ in got], ["甲乙公司", "張三"])

    def test_misread_cell_is_dropped(self):
        got, _ = self.rows([["甲公司", "1,000", "10.00", "", ""], ["李二", "500", "5.00", "", ""], ["張三", "200", "2.00", "", ""], ["錯欄", "9,000", "1.00", "", ""]])
        self.assertNotIn("錯欄", [n for n, _ in got])


class Stakes(unittest.TestCase):
    def test_threshold_seat_and_finance(self):
        r = rel({"2": [["甲股份有限公司", "B", 6.0, [], ""]], "3": [["甲股份有限公司", "D", 2.0, ["王一"], ""], ["丁商業銀行股份有限公司", "B", 12.0, [], ""]],
                 "5": [["甲股份有限公司", "D", 0.5, ["王一"], ""]]})
        self.assertTrue(r.is_stake("1", "2"))
        self.assertTrue(r.is_stake("1", "3"))      # 2% 但有董事席次
        self.assertFalse(r.is_stake("1", "5"))     # 0.5% 有席次也不算
        self.assertFalse(r.is_stake("4", "3"))     # 金融業 12% 視為理財

    def test_via_subsidiary_and_no_double_count(self):
        inv = {"1": {"period": "2026Q3", "rows": [["本公司", "甲投資有限公司", 100.0], ["本公司", "乙科技(股)公司", 4.0], ["甲投資有限公司", "乙科技股份有限公司", 3.0],
                                                 ["乙科技股份有限公司", "丙生技股份有限公司", 30.0]]}}
        r = rel({"2": [["甲投資有限公司", "D", 3.0, ["王一"], ""]]}, inv)
        self.assertEqual(r.edges[("1", "2")]["pct"], 7.0)
        self.assertNotIn(("1", "3"), r.edges)      # 乙出手的投資不算在甲頭上

    def test_same_stake_listed_in_two_tables(self):
        """合併子公司表和被投資公司表各列一次，寫法不同，持股只能算一次。"""
        inv = {"1": {"period": "2026Q3", "rows": [["甲股份有限公司", "乙科技股份有限公司", 50.7], ["本公司", "乙科技(股)公司(乙科)", 50.7, 1],
                                                 ["甲股份有限公司", "丙生技股份有限公司", 42.25], ["本公司", "丙生技股份有限公司", 13.92, 1], ["甲投資有限公司", "丙生技股份有限公司", 28.33, 1],
                                                 ["本公司", "甲投資有限公司", 40.0, 1]]}}
        r = rel(inv=inv)
        self.assertEqual(r.edges[("1", "2")]["pct"], 50.7)
        self.assertEqual(r.edges[("1", "3")]["pct"], 42.25)     # 一張表寫合計、另一張分開列

    def test_branch_company_is_not_the_listed_one(self):
        inv = {"1": {"period": "2026Q3", "rows": [["甲股份有限公司", "乙科技(深圳)有限公司", 100.0]]}}
        self.assertNotIn(("1", "2"), rel(inv=inv).edges)

    def test_listed_subsidiary_keeps_its_own_stakes(self):
        inv = {"1": {"period": "2026Q3", "rows": [["本公司", "乙科技股份有限公司(乙科技)", 60.0, 1], ["本公司", "乙科", 60.0, 1], ["乙科", "丙生技股份有限公司", 30.0, 1]]}}
        r = rel(inv=inv)
        self.assertEqual(r.edges[("1", "2")]["pct"], 60.0)
        self.assertNotIn(("1", "3"), r.edges)

    def test_joint_and_nickname_investors(self):
        inv = {"1": {"period": "2026Q3", "rows": [["本公司", "雲川興業股份有限公司 (雲川,台灣)", 100.0], ["本公司、雲川", "乙科技股份有限公司(乙科,台灣)", 29.2], ["雲川", "丙生技股份有限公司", 8.0],
                                                 ["本公司及戊", "丁商業銀行股份有限公司", 30.0]]}}
        r = rel(inv=inv)
        self.assertEqual(r.edges[("1", "2")]["pct"], 29.2)
        self.assertEqual(r.edges[("1", "3")]["pct"], 8.0)
        self.assertNotIn(("1", "4"), r.edges)      # 和另一家上市櫃公司合寫的比例，不知道各多少

    def test_same_unlisted_owner(self):
        x, bank = "萬寶投資股份有限公司", "戊人壽保險股份有限公司"
        r = rel({"1": [[x, "B", 17.6, [], ""], [bank, "B", 11.0, [], ""]], "2": [[x, "DB", 15.0, ["王一"], ""], [bank, "B", 12.0, [], ""]], "3": [["獨資投資股份有限公司", "B", 40.0, [], ""]]})
        got = B.shared_rows(r, {})
        self.assertEqual({c: [y["t"] for y in v] for c, v in got.items()}, {"1": ["萬寶投資入股"], "2": ["萬寶投資入股"]})
        self.assertEqual(B.shared_rows(r, {"1": {"甲集團"}, "2": {"甲集團"}}), {})

    def test_funds_never_count(self):
        r = rel(hold={"2": {"date": "", "file": "", "rows": [["丁商業銀行股份有限公司受託保管甲基金專戶", 30.0]]}})
        self.assertEqual(r.edges, {})


class Groups(unittest.TestCase):
    G = {"groups": [{"name": "甲集團", "core": ["1"], "entities": ["老甲投資股份有限公司"], "leaders": ["王一"], "source": ["報", "https://x"]},
                    {"name": "戊集團", "core": ["5"], "source": ["報", "https://x"]}]}

    def test_members(self):
        r = rel({"1": [["王一", "C", 3.0, [], ""]], "2": [["甲股份有限公司", "B", 15.0, [], ""], ["老甲投資股份有限公司", "D", 6.0, ["李二"], ""]],
                 "3": [["王一", "C", 1.0, [], ""]], "5": [["甲股份有限公司", "D", 30.0, ["李二"], ""]]}, groups=self.G)
        m = r.group_members()["甲集團"]
        self.assertIn("2", m)                      # 15% + 6% 合計超過 20%
        self.assertNotIn("3", m)                   # 只有董事長同名，沒有持股
        self.assertNotIn("5", m)                   # 別的集團的核心公司


class Persons(unittest.TestCase):
    def test_same_name_needs_a_link(self):
        r = rel({"1": [["王一", "C", 3.0, [], ""]], "2": [["王一", "C", 1.0, [], ""], ["甲股份有限公司", "B", 8.0, [], ""]], "3": [["王一", "C", 1.0, [], ""]]})
        rows, pending = B.person_rows(r, {})
        self.assertEqual(set(rows), {"1", "2"})
        self.assertEqual(pending[0]["name"], "王一")

    def test_indirect_holding_and_media(self):
        g = {"groups": [], "persons": [{"name": "林某", "codes": ["1", "2"], "source": ["年報", "https://x"],
                                         "media": [{"code": "3", "text": "媒體報導為股東", "source": ["中時", "https://y"]}]}]}
        r = rel({"1": [["外國甲有限公司", "C", 8.0, ["林某"], "林某"]], "2": [["澳洲公司", "D", 13.8, ["某"], ""]]},
                owners={"澳洲公司": ["2", [["林某", 59.3]]]}, groups=g)
        rows, _ = B.person_rows(r, {})
        self.assertEqual(set(rows), {"1", "2", "3"})
        self.assertEqual(rows["3"][0]["m"], 1)
        self.assertIn("透過澳洲公司持股 13.8%", rows["2"][0]["d"])
        self.assertNotIn("m", rows["1"][0])


class Funds(unittest.TestCase):
    F = [{"tag": "國發基金", "name": "行政院國家發展基金", "match": ["行政院國家發展基金管理會"], "asOf": "2026-09-30", "source": ["季報", "https://x"], "list": {"1": 0.02, "9": 5}},
         {"tag": "水牛二號", "name": "水牛二號有限合夥", "match": ["水牛二號有限合夥"], "held": [{"code": "2", "pct": 2.2, "asOf": "2025-04-29", "source": ["年報", "https://y"]}],
          "past": [{"code": "3", "text": "2020 年私募", "source": ["報導", "https://z"]}, {"code": "2", "text": "", "source": ["", ""]}]}]

    def rows(self, **kw):
        return B.fund_rows(rel(**kw), self.F)

    def test_small_stake_and_unknown_code(self):
        out = self.rows()
        self.assertEqual([x["t"] for x in out["1"]], ["國發基金"])     # 0.02% 也標
        self.assertNotIn("9", out)                                     # 不在網站上的公司略過

    def test_past_kept_apart(self):
        out = self.rows()
        self.assertEqual([(x["t"], x.get("m")) for x in out["3"]], [("水牛二號（曾投資）", 1)])
        self.assertEqual([x["t"] for x in out["2"]], ["水牛二號"])     # 查得到持股就不列曾投資
        out = self.rows(stocks={"3": [["水牛二號有限合夥", "D", 8.0, ["王一"], ""]]})
        self.assertEqual([x["t"] for x in out["3"]], ["水牛二號"])

    def test_new_filing_is_tagged_but_old_report_is_not(self):
        nd = "行政院國家發展基金管理會"
        out = self.rows(stocks={"5": [[nd, "D", 3.0, ["王一"], ""]]}, hold={"4": {"date": "2026-04-01", "rows": [[nd, 1.0]]}, "5": {"date": "", "rows": []}})
        self.assertEqual([x["t"] for x in out["5"]], ["國發基金"])     # 季報之後新增的董監持股
        self.assertNotIn("4", out)                                     # 季報名單裡沒有，年報比季報舊

    def test_every_buffalo_fund_has_its_own_tag(self):
        import json
        funds = json.loads(R.FUNDS_PATH.read_text(encoding="utf-8"))["funds"]
        self.assertEqual(len({n for f in funds for n in map(R.key, f["match"])}), len({(f["tag"], n) for f in funds for n in map(R.key, f["match"])}))
        for name, tag in (("台杉水牛投資股份有限公司", "台杉水牛一號"), ("台杉水牛六號科技有限合夥", "台杉水牛六號"), ("TAIAX LIFE SCIENCE FUND, L.P.", "台杉水牛七號")):
            out = B.fund_rows(rel(stocks={"5": [[name, "B", 11.0, [], ""]]}), funds)
            self.assertEqual([x["t"] for x in out["5"]], [tag])

    def test_newer_source_wins_and_company_claim_is_marked(self):
        f = [{"tag": "水牛一號", "name": "水牛一號", "match": ["水牛一號有限合夥"], "held": [{"code": "2", "pct": 3.9, "asOf": "2026-06-03", "source": ["乙公司網站"]}]},
             {"tag": "國發基金", "name": "國發基金", "match": ["國發基金"], "asOf": "2026-09-30", "source": ["季報"], "list": {"1": 1.0},
              "claimed": [{"code": "1", "text": "甲說有", "source": ["簡報"]}, {"code": "3", "text": "丙說有", "source": ["簡報"]}]}]
        for date, pct in (("2026-04-01", "3.9%"), ("2026-07-01", "4.9%")):
            out = B.fund_rows(rel(hold={"2": {"date": date, "rows": [["水牛一號有限合夥", 4.9]]}}), f)
            self.assertIn(pct, out["2"][0]["d"])
        self.assertEqual([(x["t"], x.get("m")) for x in out["3"]], [("國發基金（公司自述）", 1)])
        self.assertEqual([x["t"] for x in out["1"]], ["國發基金"])

    def test_other_bodies_are_not_the_fund(self):
        out = self.rows(stocks={"5": [["耀華玻璃股份有限公司管理委員會", "D", 3.0, [], ""], ["水牛三號有限合夥", "B", 11.0, [], ""]]})
        self.assertNotIn("5", out)


if __name__ == "__main__":
    unittest.main()
