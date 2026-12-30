"""毛利率轉型的規則與人工分類。不連網。"""
import unittest

from build_margin_shift import UNSORTED, build, checks, label_of, measure
from build_screener import q_index, q_label

END = q_index("2026Q3")
BOOK = {"categories": ["跨界換業務", "景氣漲價"], "labels": {}}


def company(old=15.0, new=40.0, quarters=40, high=12, op_old=2.0, op_new=20.0, month=1e5):
    margin, rev = {}, {}
    for k in range(quarters):
        i = END - quarters + 1 + k
        late = k >= quarters - high
        margin[q_label(i)] = [new if late else old, op_new if late else op_old, 1.0]
        for m in (1, 2, 3):
            rev[f"{i // 4}-{i % 4 * 3 + m:02d}"] = month * (2 if late else 1)
    return {"margin": margin, "rev": rev}


def row(code, industry="電子零組件業"):
    return {"c": code, "n": code, "m": "listed", "i": industry, "cap": 1e9}


class MarginShiftTests(unittest.TestCase):
    def passes(self, fin, industry="電子零組件業", ref=0.0):
        x = measure(fin, END)
        return x is not None and all(checks(x, industry, ref))

    def test_clear_shift_passes_with_right_figures(self):
        x = measure(company(), END)
        self.assertEqual((x["old"], x["now"], x["rise"], x["hold"]), (15.0, 40.0, 25.0, 8))
        self.assertAlmostEqual(x["gross"] / x["grossOld"], 2 * 40 / 15)
        self.assertTrue(self.passes(company()))

    def test_each_rule_can_reject(self):
        self.assertFalse(self.passes(company(), "生技醫療業"))
        self.assertFalse(self.passes(company(), "金融保險業"))
        self.assertFalse(self.passes(company(month=1e4)))              # 營收不到 5 億
        self.assertFalse(self.passes(company(old=26, new=60)))         # 以前就不低
        self.assertFalse(self.passes(company(new=29)))                 # 現在不到 30%
        self.assertFalse(self.passes(company(high=6)))                 # 站上高毛利不到 7 季
        self.assertFalse(self.passes(company(op_new=6)))               # 本業沒有跟上
        self.assertFalse(self.passes(company(), ref=18))               # 同產業一起漲
        self.assertIsNone(measure(company(quarters=19), END))          # 歷史太短

    def test_return_to_an_old_high_is_not_a_shift(self):
        fin = company(quarters=48)
        for i in range(END - 47, END - 39):                            # 基期以前就有過 38%
            fin["margin"][q_label(i)][0] = 38.0
        x = measure(fin, END)
        self.assertEqual((x["old"], x["oldHigh"], x["now"]), (15.0, 38.0, 40.0))
        self.assertFalse(self.passes(fin))

    def test_missing_recent_quarter_is_left_out(self):
        fin = company()
        del fin["margin"]["2026Q1"]
        self.assertIsNone(measure(fin, END))

    def test_new_entry_is_unsorted_and_labels_survive(self):
        book = {**BOOK, "labels": {"1111": {"cat": "跨界換業務", "why": "換做別的", "checked": True},
                                   "3333": {"cat": "轉型"}}}
        rows = [row("1111"), row("2222"), row("3333")] + [row(str(4000 + i)) for i in range(5)]
        fins = {c: company() for c in ("1111", "2222", "3333")}
        fins.update({str(4000 + i): company(new=16.0, op_new=2.0) for i in range(5)})
        for _ in range(2):  # 重算不會動到分類
            got = {s["c"]: s for s in build(rows, fins, book)["stocks"]}
            self.assertEqual(set(got), {"1111", "2222", "3333"})
            self.assertEqual((got["1111"]["cat"], got["1111"]["checked"]), ("跨界換業務", True))
            self.assertEqual(got["2222"]["cat"], UNSORTED)
            self.assertEqual(got["3333"]["cat"], UNSORTED)             # 不在清單裡的分類名稱不採用
        self.assertEqual(label_of("9999", book), {"cat": UNSORTED})


if __name__ == "__main__":
    unittest.main()
