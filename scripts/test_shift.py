"""轉型觀察名單的規則、換季與人工判斷。不連網。"""
import unittest
from datetime import date

import build_shift as B
from build_screener import q_index

END = q_index("2026Q3")


def quarters(values, last=END):
    return {last - len(values) + 1 + i: v for i, v in enumerate(values)}


class SaidTests(unittest.TestCase):
    def test_theme_or_word_is_needed_outside_bio(self):
        self.assertTrue(B.said("公司跨足機器人", [], False))
        self.assertTrue(B.said("800G 產品", ["800G/1.6T光通訊"], False))
        self.assertFalse(B.said("既有產品穩定成長", [], False))
        self.assertTrue(B.said("二期臨床收案中", [], True))

    def test_nothing_mentioned_is_not_said(self):
        for t in ("", "未提及", "未提及新領域。", "無資料", "（簡報未揭露）", "無明確新領域，轉型未提"):
            self.assertFalse(B.said(t, [], True), t)


    def test_plain_words_about_new_business_count(self):
        for t in ("移工生態系：機票平台、電商（起步階段）、導入 AI 功能", "短劇內容、德州撲克（線下場館與線上平台）；直播+電商",
                  "光電事業在觀音廠生產監視器，並拓展電子紙與工控應用", "自製 EPF 膠膜（台灣基地）、智能氛圍燈與電裝"):
            self.assertTrue(B.said(t, [], False), t)

    def test_other_topics_do_not_count(self):
        for t in ("內容較少：簡報僅含財務報表，未介紹產品線與新領域布局", "簡報僅列廠區：無錫、越南；未提新領域。",
                  "原料分批鎖價與價格轉嫁機制：原鋁價格波動時逐步反映於售價。原料價格趨勢：鋁價具支撐", "泰國鑽孔產能；鑽針與鑽孔產能大幅擴充。",
                  "資產活化：竹北廠、蘆竹廠分別出租，年租金近 3 億元"):
            self.assertFalse(B.said(t, [], False), t)

    def test_tidy_keeps_the_word_inferred(self):
        self.assertEqual(B.tidy("液冷機種（法說彙整）；載板（p9、p13，推論）；無人機（p.6、p.20-21）"), "液冷機種；載板（推論）；無人機")
        self.assertEqual(B.tidy("DRAM 1P（p13；法說彙整）、PWF（美光）"), "DRAM 1P、PWF（美光）")


class ProofTests(unittest.TestCase):
    def test_two_of_three(self):
        s = lambda **k: B.stage_of(**{**dict(bio=False, rev=None, gm=(None, None), con=None, done=None), **k})
        self.assertEqual(s(rev=20.0)[0], "said")
        self.assertEqual(s(rev=20.0, gm=(2.0, 1.0)), ("proof", ["rev", "gm"]))
        self.assertEqual(s(rev=20.0, gm=(5.0, 0.9))[0], "said")        # 前一季沒有跟上
        self.assertEqual(s(rev=20.0, gm=(5.0, None))[0], "said")       # 前一季查不到
        self.assertEqual(s(rev=20.0, con=(50.0, 3.0))[0], "proof")
        self.assertEqual(s(rev=20.0, con=(500.0, 2.9))[0], "said")     # 合約負債金額太小
        self.assertEqual(s(bio=True, rev=24.0, gm=(3.0, None))[0], "said")
        self.assertEqual(s(bio=True, rev=25.0, gm=(3.0, None))[0], "proof")

    def test_revenue_uses_three_months_and_rejects_stale(self):
        rev = {f"{y}-{m:02d}": 100.0 * (2 if y == 2026 else 1) for y in (2025, 2026) for m in range(1, 12)}
        self.assertEqual(B.revenue_yoy(rev, "2026-11"), (100.0, "2026-11"))
        self.assertEqual(B.revenue_yoy(rev, "2026-12"), (100.0, "2026-11"))   # 剛換月，還沒公布的照用上個月
        self.assertIsNone(B.revenue_yoy(rev, "2027-01"))
        del rev["2025-10"]
        self.assertIsNone(B.revenue_yoy(rev, "2026-11"))

    def test_contract_falls_back_to_total(self):
        periods = {q: {"revenue": 100} for q in ("2025Q4", "2026Q1", "2026Q2", "2026Q3")}
        row = {"contractCurrent": None, "contractTotal": 40, "contractTotalPeriod": "2026Q3", "contractTotalChange": {"yoy": 60.0}}
        self.assertEqual(B.contract(row, periods), (60.0, 10.0, "2026Q3"))
        del periods["2025Q4"]
        self.assertIsNone(B.contract(row, periods))


class WeakBaseTests(unittest.TestCase):
    def test_normal_base_is_last_year(self):
        self.assertEqual(B.gm_change(quarters([10.0, 0, 0, 0, 25.0]), END), (15.0, False))
        self.assertEqual(B.gm_change(quarters([0.0, 9, 9, 9, 5.0]), END), (5.0, False))
        self.assertIsNone(B.gm_change(quarters([10.0, 0, 0, 25.0]), END))

    def test_negative_base_uses_three_year_median(self):
        back = quarters([24.0] * 11 + [-242.0, -9.0, 18.0, 24.0, 16.0])
        self.assertEqual(B.gm_change(back, END), (-8.0, True))                     # 只是恢復原狀
        better = quarters([2.0] * 11 + [-6.5, 5.0, 10.0, 30.0, 47.5])
        self.assertEqual(B.gm_change(better, END), (45.5, True))

    def test_median_never_below_zero(self):
        self.assertEqual(B.gm_change(quarters([-50.0] * 12 + [0, 0, 0, 9.0]), END), (9.0, True))
        self.assertEqual(B.gm_change(quarters([-14.0, 0, 0, 0, -2.7]), END), (-2.7, True))   # 上市不久也能算，現在還是負的不算進步


class ConfirmTests(unittest.TestCase):
    SALES = {i: 100.0 for i in range(END - 40, END + 5)}

    def run_rule(self, values, last=END):
        gm = quarters(values, last)
        return B.confirm(gm, B.old_margin(gm, last), B.recent_margin(gm, self.SALES, last), last)

    def test_six_of_eight_quarters(self):
        got = self.run_rule([10.0] * 14 + [22.0] * 6)
        self.assertEqual((got["old"], got["now"]), (10.0, 22.0))
        self.assertIsNotNone(self.run_rule([10.0] * 12 + [22.0, 22.0, 9.0, 9.0] + [22.0] * 4))    # 中間掉下來兩季還算
        self.assertIsNone(self.run_rule([10.0] * 12 + [22.0, 9.0, 9.0, 9.0] + [22.0] * 4))
        self.assertIsNone(self.run_rule([10.0] * 14 + [19.9] * 6))

    def test_base_is_before_the_last_eight_quarters(self):
        self.assertIsNone(self.run_rule([10.0] * 9 + [22.0] * 8))                                 # 以前不到 10 季
        self.assertIsNotNone(self.run_rule([10.0] * 10 + [22.0] * 8))
        old = B.old_margin(quarters([10.0] * 10 + [22.0] * 8), END)
        self.assertEqual(old, (10.0, END - 17, END - 8))                                          # 標示真的有資料的季

    def test_recent_margin_is_weighted_by_sales(self):
        gm = quarters([10.0, 10.0, 10.0, 50.0])
        self.assertEqual(B.recent_margin(gm, {**self.SALES, END: 300.0}, END), 30.0)
        self.assertIsNone(B.recent_margin(gm, {}, END))

    def test_weaker(self):
        self.assertEqual(B.weaker(quarters([30.0] * 4 + [24.0]), {END: 5.0}, END), ["gm"])
        self.assertEqual(B.weaker(quarters([30.0] * 4 + [25.0]), {END: -1.0}, END), ["op"])
        self.assertEqual(B.stage_of(False, None, (None, None), None, {"faded": ["op"]})[0], "faded")
        self.assertEqual(B.stage_of(False, None, (None, None), None, {"faded": []})[0], "confirmed")

    def test_next_quarter_moves_the_window(self):
        self.assertIsNotNone(self.run_rule([10.0] * 14 + [30.0] * 6))
        self.assertIsNone(self.run_rule([10.0] * 14 + [30.0] * 6 + [-60.0], END + 1))

    def test_quarter_needs_three_months(self):
        got = B.quarter_revenue({"2026-07": 1, "2026-08": 2, "2026-09": 3, "2026-10": 4, "2026-11": 5})
        self.assertEqual(got, {END: 6})


class CoreTests(unittest.TestCase):
    def test_limits(self):
        core = lambda **k: B.in_core(**{**dict(bio=False, industry="半導體業", sold=5e5, old=(30.0, 0, 0), now=44.9), **k})
        self.assertTrue(core())
        for bad in (dict(sold=4.9e5), dict(sold=None), dict(old=(30.1, 0, 0)), dict(old=None), dict(now=45.0), dict(industry="建材營造"), dict(industry="航運業")):
            self.assertFalse(core(**bad), bad)
        self.assertTrue(core(bio=True, sold=1e5, old=None, now=90.0))
        self.assertFalse(core(bio=True, sold=9e4))


class BioTests(unittest.TestCase):
    """半年：最近 4 個半年 8 季，之前至少 4 個半年"""
    def run_rule(self, early, late, sales=60_000.0):
        gm = quarters([v for v in early + late for _ in (0, 1)], END + 1)      # 2026Q4 是下半年的第二季
        return B.confirm_bio(gm, {i: sales for i in gm}, END + 1)

    def test_new_level_by_halves(self):
        got = self.run_rule([20.0] * 5, [50.0] * 4)
        self.assertEqual((got["old"], got["now"], got["from"], got["to"]), (20.0, 50.0, "2022下半年", "2024上半年"))
        self.assertIsNone(self.run_rule([20.0] * 5, [50.0, 28.0, 50.0, 50.0]))     # 有一個半年沒站穩
        self.assertIsNone(self.run_rule([41.0] * 5, [70.0] * 4))                   # 以前就不低
        self.assertIsNone(self.run_rule([20.0] * 5, [39.0] * 4))
        self.assertIsNone(self.run_rule([20.0] * 2, [50.0] * 4))                   # 歷史太短
        self.assertIsNone(self.run_rule([20.0] * 5, [50.0] * 4, 24_000.0))         # 一年不到 1 億
        self.assertIsNone(self.run_rule([60.0] + [20.0] * 5, [50.0] * 4))          # 沒有高過更早的最高點

    def test_half_year_reports_and_first_quarter_only(self):
        g, r = B.halves({END - 1: 30.0, END: 40.0}, {END - 2: 10.0, END - 1: 10.0, END: 10.0}, END)
        self.assertEqual(g, {(END - 1) // 2: 30.0, END // 2: 40.0})
        self.assertEqual(r, {(END - 1) // 2: 20.0, END // 2: 10.0})
        self.assertEqual((B.half_label(END // 2), B.half_label(END // 2 - 1)), ("2026下半年", "2026上半年"))


class NewestTests(unittest.TestCase):
    def test_newest_waits_for_the_majority(self):
        self.assertEqual(B.newest(["2026Q3"] * 5 + ["2026Q4"] * 4 + [None]), "2026Q3")
        self.assertEqual(B.newest(["2026Q3"] * 4 + ["2026Q4"] * 5), "2026Q4")


class PriceTests(unittest.TestCase):
    ROWS = [("2024-12-30", 5000), ("2025-12-30", 10000), ("2026-06-30", 8000), ("2026-12-30", 6000)]

    def test_returns_restore_share_events(self):
        got = B.returns(self.ROWS, [("2026-08-03", 2.0)], date(2026, 12, 30))
        self.assertEqual(got, {"6": 50.0, "12": 20.0, "24": 140.0})

    def test_no_price_near_the_base_day(self):
        self.assertEqual(B.returns(self.ROWS[2:], [], date(2026, 12, 30)), {"6": -25.0})
        self.assertEqual(B.returns(self.ROWS, [], date(2027, 3, 1)), {})               # 停止交易

    def test_groups(self):
        self.assertEqual([B.price_group(y, 36.1) for y in (36.1, 36.2, 59.9, 60.0)], ["behind", "ahead", "ahead", "hot"])
        self.assertEqual(B.price_group(65.0, 70.0), "behind")
        self.assertIsNone(B.price_group(None, 36.1))


class JudgeTests(unittest.TestCase):
    BOOK = {"choices": ["轉型", "景氣漲價"], "marks": {"1111": {"mark": "景氣漲價", "why": "記憶體漲價"}, "2222": {"mark": "亂寫"}}}

    def test_only_people_can_say_shift(self):
        self.assertEqual(B.judge("1111", self.BOOK, True), {"mark": "景氣漲價", "by": "人工", "checked": False, "why": "記憶體漲價"})
        self.assertEqual(B.judge("2222", self.BOOK, False)["mark"], B.UNJUDGED)
        self.assertEqual(B.judge("9999", self.BOOK, False), {"mark": B.UNJUDGED, "by": "自動", "checked": False})
        self.assertEqual(B.judge("9999", self.BOOK, True)["mark"], B.PEERS)

    def test_peers_need_five_companies(self):
        tags = {str(i): ["記憶體"] for i in range(5)}
        self.assertEqual(B.peers_up(["0"], tags, {str(i): 6.0 for i in range(5)}), {"0": ["記憶體", 5, 6.0]})
        self.assertEqual(B.peers_up(["0"], tags, {str(i): 6.0 for i in range(4)}), {})
        self.assertEqual(B.peers_up(["0"], tags, {str(i): 4.9 for i in range(5)}), {})

    def test_label_file_is_usable(self):
        book = B.read_json(B.LABELS, {})
        self.assertTrue(book["marks"])
        for c, v in book["marks"].items():
            self.assertIn(v["mark"], book["choices"], c)


if __name__ == "__main__":
    unittest.main()
