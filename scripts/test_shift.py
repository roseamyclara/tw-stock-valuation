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
    def test_new_level_held_six_quarters(self):
        gm = quarters([10.0] * 14 + [22.0] * 6)
        got = B.confirm(gm, {END: 5.0}, END)
        self.assertEqual((got["old"], got["now"], got["faded"]), (10.0, 22.0, []))
        self.assertIsNone(B.confirm(quarters([10.0] * 15 + [22.0] * 5), {}, END))
        self.assertIsNone(B.confirm(quarters([10.0] * 14 + [19.9] * 6), {}, END))
        self.assertIsNone(B.confirm(quarters([10.0] * 13 + [22.0] * 6), {}, END))   # 不到 20 季

    def test_fading(self):
        gm = quarters([10.0] * 14 + [30.0] * 5 + [24.0])
        self.assertEqual(B.confirm(gm, {END: 5.0}, END)["faded"], ["gm"])
        gm[END] = 25.0
        self.assertEqual(B.confirm(gm, {END: -1.0}, END)["faded"], ["op"])
        self.assertEqual(B.stage_of(False, None, (None, None), None, {"faded": ["op"]})[0], "faded")

    def test_next_quarter_moves_the_window(self):
        gm = quarters([10.0] * 14 + [30.0] * 6)
        self.assertEqual(B.confirm(gm, {}, END)["now"], 30.0)
        gm[END + 1] = 14.0
        self.assertIsNone(B.confirm(gm, {}, END + 1))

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
