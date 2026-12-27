"""發行股數的解析與整理：python -m unittest test_shares"""
import json
import unittest
from datetime import date

import kline as K
import shares as S


class Parse(unittest.TestCase):
    def test_listed(self):
        t = json.dumps({"stat": "OK", "date": "20261224", "fields": ["證券代號", "證券名稱", "國際證券編碼", "發行股數"],
                        "data": [["2330", "台積電", "TW", "25,932,364,970"], ["00878", "ETF", "TW", "1,000"], ["9999", "空", "", "0"]]})
        self.assertEqual(S.parse_listed(t, date(2026, 12, 24)), {"2330": 25932364970})
        with self.assertRaises(K.Unexpected):
            S.parse_listed(t, date(2026, 12, 23))
        self.assertIsNone(S.parse_listed('{"stat":"很抱歉，沒有符合條件的資料!"}', date(2026, 12, 25)))

    def test_otc(self):
        t = json.dumps({"date": "20261224", "tables": [{"fields": ["代號", "名稱", "收盤 ", "發行股數 "], "data": [["1815", "富喬", "86.90", "614,627,462"]]}]})
        self.assertEqual(S.parse_otc(t, date(2026, 12, 24)), {"1815": 614627462})

    def test_esb(self):
        t = 'TITLE,x\nDATADATE,日期:115年12月24日\nHEADER,證券代號,證券名稱,發行股數\nBODY,"6920 ","恆勁科技","1,234,000"\n'
        self.assertEqual(S.parse_esb(t, date(2026, 12, 24)), {"6920": 1234000})
        with self.assertRaises(K.Unexpected):
            S.parse_esb(t, date(2026, 12, 23))
        old = 'TITLE,x\nDATADATE,交易日期: 96年01月31日\nHEADER,證券代號,名稱,股本\nBODY,"1563  ","巧新  ","2,173         "\n'
        self.assertEqual(S.parse_esb(old, date(2007, 1, 31)), {"1563": 217300000})


class Build(unittest.TestCase):
    def run_add(self, rows, events=()):
        q = []
        for d, n in rows:
            S.add(q, d, n, list(events))
        return q

    def test_plain_change_uses_the_day_it_was_seen(self):
        self.assertEqual(self.run_add([("2020-01-03", 1000000), ("2020-01-10", 1000500), ("2020-01-17", 1100000)]),
                         [("2020-01-03", 1000000), ("2020-01-17", 1100000)])

    def test_stock_dividend_counts_from_ex_date(self):
        q = self.run_add([("2020-07-03", 1000000), ("2020-08-14", 1100000)], [("2020-07-08", 1.1)])
        self.assertEqual(q[-1], ("2020-07-08", 1100000))

    def test_unrelated_or_old_event_is_ignored(self):
        q = self.run_add([("2020-07-03", 1000000), ("2020-08-14", 1300000)], [("2020-07-08", 1.1)])
        self.assertEqual(q[-1][0], "2020-08-14")
        q = self.run_add([("2020-01-03", 1000000), ("2020-08-14", 1100000)], [("2020-02-08", 1.1)])
        self.assertEqual(q[-1][0], "2020-08-14")

    def test_reduction_and_split(self):
        self.assertEqual(self.run_add([("2020-07-03", 1000000), ("2020-07-31", 600000)], [("2020-07-27", 0.6)])[-1], ("2020-07-27", 600000))
        self.assertEqual(self.run_add([("2020-07-03", 1000000), ("2020-07-31", 10000000)], [("2020-07-27", 10.0)])[-1], ("2020-07-27", 10000000))

    def test_unlisted_reduction_uses_resume_day(self):
        halts = S.resumes([("2010-07-01", 5.0), ("2010-07-20", 10.2), ("2010-07-21", 10.0)])
        self.assertEqual(halts[0][0], "2010-07-20")
        q = []
        S.add(q, "2010-06-30", 1000000, [], halts)
        S.add(q, "2010-07-30", 500000, [], halts, "2010-06-30")
        self.assertEqual(q[-1], ("2010-07-20", 500000))
        q = []                                     # 增資和停牌無關，照查到的那天算
        S.add(q, "2010-06-30", 1000000, [], halts)
        S.add(q, "2010-07-30", 2000000, [], halts, "2010-06-30")
        self.assertEqual(q[-1][0], "2010-07-30")

    def fix(self, rows, prices):
        return [n for _, n in S.fix_typos(rows, prices)]

    def test_missing_or_extra_zero_is_fixed(self):
        flat = [("2009-01-05", 3000), ("2030-01-01", 3100)]
        rows = [("2025-07-31", 39000000), ("2025-08-29", 4000000), ("2025-12-31", 4000000), ("2026-01-30", 40000000), ("2026-02-26", 40000000)]
        self.assertEqual(self.fix(rows, flat), [39000000] + [40000000] * 4)
        rows = [("2020-01-31", 513956000), ("2020-02-27", 5139560000), ("2020-03-31", 513956000)]
        self.assertEqual(self.fix(rows, flat), [513956000] * 3)
        # 錯的那段結束時剛好也有配股 5%：不能反過來把前面的都改掉
        rows = [("2010-03-31", 80811500), ("2010-04-30", 80811500), ("2010-05-31", 808115000), ("2010-08-31", 84852075), ("2010-09-30", 84852075)]
        self.assertEqual(self.fix(rows, flat), [80811500] * 3 + [84852075] * 2)
        rows = [("2025-08-29", 20784544), ("2025-10-31", 207845445), ("2025-11-28", 207845445)]   # 剛上市就錯
        self.assertEqual(self.fix(rows, flat), [207845440, 207845445, 207845445])

    def test_other_glitch_is_replaced(self):
        flat = [("2005-01-05", 3000), ("2030-01-01", 3100)]
        rows = [("2005-07-29", 102046302), ("2005-08-31", 6454127), ("2005-09-30", 108500429)]
        self.assertEqual(self.fix(rows, flat), [102046302, 102046302, 108500429])
        rows = [("2008-07-31", 171701764), ("2008-08-29", 19087736200), ("2008-09-30", 190877362)]
        self.assertEqual(self.fix(rows, flat), [171701764, 171701764, 190877362])

    def test_reduction_with_new_shares(self):
        q = []
        S.add(q, "2016-08-31", 46757586, [("2016-09-10", 0.1611336)])
        S.add(q, "2016-09-30", 15760000, [("2016-09-10", 0.1611336)], (), "2016-08-31")
        self.assertEqual(q[1:], [("2016-09-10", round(46757586 * 0.1611336)), ("2016-09-30", 15760000)])

    def test_real_split_or_reduction_is_kept(self):
        rows = [("2025-07-11", 155489786), ("2025-07-18", 1554897860), ("2025-07-25", 1554897860)]
        self.assertEqual(self.fix(rows, [("2025-07-10", 121500), ("2025-07-21", 13350)]), [n for _, n in rows])
        rows = [("2008-08-29", 237681546), ("2008-09-30", 23768155), ("2008-10-31", 23768155)]
        self.assertEqual(self.fix(rows, [("2008-08-29", 156), ("2008-10-14", 1400)]), [n for _, n in rows])

    def test_factor(self):
        self.assertAlmostEqual(S.factor(["2020-01-01", 1.0, 0.1]), 1.1)
        self.assertAlmostEqual(S.factor(["2020-01-01", 0, 0, 0.6, 1]), 0.6)

    def test_encode_round_trip(self):
        q = [("2004-02-11", 20222000000), ("2004-07-01", 0), ("2010-01-04", 25902706000)]
        self.assertEqual(S.decode(S.encode(q)), q)

    def test_samples(self):
        a, b = S.samples(["2020-01-02", "2020-01-03", "2020-01-10", "2020-01-30", "2020-02-03"])
        self.assertEqual(a, ["2020-01-02", "2020-01-30", "2020-02-03"])
        self.assertEqual(b, ["2020-01-03", "2020-01-10"])


if __name__ == "__main__":
    unittest.main()
