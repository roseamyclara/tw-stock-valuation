"""kline.py：解析、格式往返、每日更新的定案規則。樣本欄位取自官方實際回應。"""
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

import kline as K


def listed(day, rows):
    return json.dumps({"stat": "OK", "date": day, "tables": [
        {"title": "大盤統計資訊", "fields": ["成交統計", "成交金額(元)"], "data": [["總計", "1"]]},
        {"title": "每日收盤行情", "fields": ["證券代號", "證券名稱", "成交股數", "成交筆數", "成交金額", "開盤價", "最高價",
                                     "最低價", "收盤價", "漲跌(+/-)", "漲跌價差"], "data": rows}]})


class Parse(unittest.TestCase):
    def test_listed(self):
        text = listed("20261224", [
            ["2330", "台積電", "39,511,138", "1", "1", "1,065.00", "1,070.00", "1,060.00", "1,064.50", "+", "1"],
            ["1111", "沒成交", "0", "0", "0", "--", "--", "--", "--", "", "0"],
            ["00878", "ETF", "1,000", "1", "1", "20", "20", "20", "20", "", "0"]])
        got = K.parse_listed(text, date(2026, 12, 24))
        self.assertEqual(got, {"2330": ["台積電", [106500, 107000, 106000, 106450, 39511]], "1111": ["沒成交", None]})
        with self.assertRaises(K.Unexpected):
            K.parse_listed(text, date(2026, 12, 23))
        self.assertIsNone(K.parse_listed('{"stat":"很抱歉，沒有符合條件的資料!"}', date(2026, 12, 25)))
        with self.assertRaises(K.Unexpected):
            K.parse_listed("<html>", date(2026, 12, 25))

    def test_otc_merges_managed_stocks_and_checks_date(self):
        f = ["代號", "名稱", "收盤 ", "漲跌", "開盤 ", "最高 ", "最低", "均價", "成交股數  ", " 成交金額(元)"]
        doc = {"date": "20070702", "stat": "ok", "tables": [
            {"title": "上櫃股票行情", "fields": f, "data": [["9962", "有益", "44.00", "+0.30", "43.70", "44.20", "43.20", "43.62", "751,210", "1"]]},
            {"title": "管理股票", "fields": f, "data": [["1462", "東雲", "0.52", "+0.03", "0.52", "0.52", "0.50", "0.52", "1,702,996", "1"],
                                                    ["5501", "停牌", "---", "---", "---", "---", "---", "---", "0", "0"]]}]}
        got = K.parse_otc(json.dumps(doc), date(2007, 7, 2))
        self.assertEqual(got["9962"], ["有益", [4370, 4420, 4320, 4400, 751]])
        self.assertEqual(got["1462"][1], [52, 52, 50, 52, 1703])
        self.assertIsNone(got["5501"][1])
        with self.assertRaises(K.Unexpected):
            K.parse_otc(json.dumps(doc), date(2007, 7, 3))
        doc["tables"] = [{"title": "上櫃股票行情", "fields": f, "data": []}]
        self.assertIsNone(K.parse_otc(json.dumps(doc), date(2007, 7, 2)))

    ESB = ("TITLE,興櫃股票日行情表(電腦議價點選成交)\r\nDATADATE,日期:102年01月02日\r\nALIGN,C,L\r\n"
           "HEADER,證券代號,名稱,最高買,最低賣,日均價,前日均價,漲跌,漲跌幅,最高,最低,最後,成交量,成交金額,筆數,發行股數,上市櫃日期,進度\r\n"
           'BODY,"1260  ","富味鄉   ","43.00  ","44.73  ","42.77  ","42.34  ","+0.43 ","+1.02 ","43.30  ","42.00  ","43.30  ","10,000 ","427,750 ","7 ","49,500,000 ","0 "," "\r\n'
           'BODY,"1336  ","台翰     ","70.00  ","73.00  ","-      ","71.69  ","- ","- ","-      ","-      ","-      ","- ","- ","- ","438 ","0 "," "\r\n'
           'BODY,"1999  ","新登錄   ","70.00  ","73.00  ","50.00  ","-  ","- ","- ","55.00 ","45.00  ","46.00  ","300 ","- ","- ","438 ","0 "," "\r\n')

    def test_esb_uses_average_prices(self):
        got = K.parse_esb(self.ESB, date(2013, 1, 2))
        self.assertEqual(got["1260"], ["富味鄉", [4234, 4330, 4200, 4277, 10]])
        self.assertIsNone(got["1336"][1])
        self.assertEqual(got["1999"][1], [5000, 5500, 4500, 5000, 0])
        with self.assertRaises(K.Unexpected):
            K.parse_esb(self.ESB, date(2013, 1, 3))
        self.assertIsNone(K.parse_esb("<!DOCTYPE html><html><head><title>404 - 證券櫃檯買賣中心", date(2013, 1, 1)))
        with self.assertRaises(K.Unexpected):
            K.parse_esb("error code: 522\n", date(2013, 1, 1))

    def test_stock_month(self):
        f = ["日 期", "成交仟股", "成交仟元", "開盤", "最高", "最低", "收盤", "漲跌", "筆數"]
        doc = {"code": "5347", "tables": [{"fields": f, "data": [["88/01/05", "787", "14,420", "18.60", "18.80", "18.20", "18.20", "-0.90", "227"],
                                                                  ["88/01/06＊", "0", "0", "--", "--", "--", "--", "0", "0"]]}]}
        self.assertEqual(K.parse_stock_month(json.dumps(doc), "5347"), {"1999-01-05": [1860, 1880, 1820, 1820, 787]})
        with self.assertRaises(K.Unexpected):
            K.parse_stock_month(json.dumps(doc), "5348")
        self.assertEqual(K.parse_stock_month('{"tables":[{"fields":[],"data":[]}]}', "5347"), {})


class Format(unittest.TestCase):
    ROWS = [("2013-01-02", "e", [4234, 4230, 4200, 4277, 10]),      # 興櫃：開可能高於最高
            ("2013-01-03", "e", [4277, 4300, 4100, 4100, 0]),
            ("2014-06-03", "o", [5000, 5350, 4990, 5350, 12000])]

    def test_base_roundtrip(self):
        doc = json.loads(json.dumps(K.encode_base("1260", self.ROWS)))
        self.assertEqual(K.decode_base(doc), self.ROWS)
        self.assertEqual(doc["m"], [["2013-01-02", "e"], ["2014-06-03", "o"]])

    def test_year_roundtrip_and_no_rewrite(self):
        data = {"1260": {d: (m, r) for d, m, r in self.ROWS[:2]}, "1269": {"2013-01-03": ("e", [1, 2, 1, 2, 3])}, "2330": {}}
        with tempfile.TemporaryDirectory() as t:
            out = Path(t)
            ver = K.write_year("2013", data, out)
            self.assertEqual(set(ver), {"2013/12"})
            p = out / "y" / "2013" / "12.json"
            before = p.stat().st_mtime_ns
            back = K.read_year("2013", out)
            self.assertEqual(back, {k: v for k, v in data.items() if v})
            self.assertEqual(K.write_year("2013", back, out), ver)
            self.assertEqual(p.stat().st_mtime_ns, before)

    def test_reused_code_keeps_current_company(self):
        rows = [("2005-01-03", "l", [1, 1, 1, 1, 1]), ("2005-01-04", "l", [1, 1, 1, 1, 1]), ("2020-05-04", "e", [2, 2, 2, 2, 2])]
        self.assertEqual(K.drop_reused(rows, {"2005-01-04": "舊公司", "2020-05-04": "新公司"}), rows[2:])
        self.assertEqual(K.drop_reused(rows, {"2005-01-04": "同一家", "2020-05-04": "同一家"}), rows)
        self.assertEqual(K.drop_reused(rows, {"2005-01-04": "巨有", "2020-05-04": "巨有科技"}), rows)
        self.assertEqual(K.drop_reused(rows, {"2005-01-04": "亞全", "2020-05-04": "基因"}), rows)


class Stocks(unittest.TestCase):
    """少數個股先行：興櫃個股歷史行情、面額變更、只開放幾檔。"""

    def test_esb_month(self):
        f = ["日期", "成交股數", "成交金額(元)", "成交最高", "成交最低", "成交均價", "筆數",
             "成交股數", "成交金額(元)", "成交最高", "成交最低", "成交均價", "筆數"]
        doc = {"stat": "ok", "date": "20200801", "tables": [{"title": "興櫃個股歷史行情", "fields": f, "data": [
            ["109/08/17", "67,997", "1", "109.00", "106.00", "107.81", "64", "470,000", "1", "100.00", "100.00", "100.00", "1"],
            ["109/08/18", "0", "0", "0.00", "0.00", "0.00", "0", "0", "0", "0.00", "0.00", "0.00", "0"],
            ["109/08/19", "1,000", "1", "110.00", "110.00", "110.00", "1", "0", "0", "0.00", "0.00", "0.00", "0"]]}]}
        got = K.parse_esb_month(json.dumps(doc), "6696")
        self.assertEqual(got, {"2020-08-17": [10781, 10900, 10600, 10781, 68], "2020-08-19": [11000, 11000, 11000, 11000, 1]})
        self.assertEqual(K.esb_opens(got)["2020-08-19"], [10781, 11000, 11000, 11000, 1])
        self.assertEqual(K.parse_esb_month('{"stat":"查無股票代碼6696於107年09月之歷史資料","tables":[]}', "6696"), {})
        with self.assertRaises(K.Unexpected):
            K.parse_esb_month('{"stat":"系統忙碌"}', "6696")

    def test_official_split_lists(self):
        twse = json.dumps({"stat": "OK", "data": [["114/07/21", "6919", "康霈*", "1,215.00", "121.50", "", "", "", ""]]})
        tpex = json.dumps({"tables": [{"data": [
            ["1110905", "6548", "長科*   ", "90.60", "36.24", "", ""], ["1111212", "3093", "港建*", "109.50", "27.38", "", ""],
            ["1111213", "1111", "看不懂", "100", "31", "", ""]]}]})
        self.assertEqual(K.parse_splits(twse), {"6919": [["2025-07-21", 10]]})
        self.assertEqual(K.parse_splits(tpex), {"6548": [["2022-09-05", 2.5]], "3093": [["2022-12-12", 4]]})
        self.assertEqual(K.merge_splits({"6919": [("2024-03-29", 2)]}, K.parse_splits(twse), {"6919": [["2025-07-21", 9]]}),
                         {"6919": [["2024-03-29", 2], ["2025-07-21", 10]]})

    def test_split_is_listed_only_after_new_shares_trade(self):
        with tempfile.TemporaryDirectory() as t:
            idx = {"asOf": "2026-12-24", "ver": {}}
            splits = {"6870": [["2026-12-28", 4]], "6919": [["2025-07-21", 10]], "9999": [["2020-01-01", 2]]}
            K.write_index(idx, {"6870", "6919"}, splits, Path(t))
            self.assertEqual(idx["splits"], {"6919": [["2025-07-21", 10]]})
            idx["asOf"] = "2026-12-28"
            K.write_index(idx, {"6870", "6919"}, splits, Path(t))
            self.assertIn("6870", idx["splits"])

    def test_first_day_after_split_opens_in_new_shares(self):
        rows = {"2026-08-19": ("e", [90000, 96000, 87700, 93093, 1860]), "2026-08-31": ("e", [93093, 10900, 8970, 9604, 23297])}
        for _ in range(2):   # 每日更新會重跑，結果要一樣
            K.split_opens(K.SPLITS["6696"], rows)
            self.assertEqual(rows["2026-08-31"], ("e", [9309, 10900, 8970, 9604, 23297]))
        self.assertEqual(rows["2026-08-19"][1][0], 90000)


class Partial(unittest.TestCase):
    def test_cut_where_an_unfinished_market_begins(self):
        r = [1, 1, 1, 1, 1]
        moved = {"2010-05-03": ("o", r), "2015-01-05": ("o", r), "2021-12-13": ("l", r), "2026-01-02": ("l", r)}
        self.assertEqual(K.gap_start(moved, {"l": "2021-12-11"}), "2021-12-13")       # 2015～2021 還沒補
        self.assertIsNone(K.gap_start(moved, {}))
        later = {"2024-05-03": ("e", r), "2025-03-03": ("l", r)}
        self.assertIsNone(K.gap_start(later, {"l": "2021-12-11"}))                    # 補到的範圍內才上市，前後相連
        self.assertEqual(K.gap_start(later, {"l": "2021-12-11", "e": "2024-04-30"}), "2024-05-03")
        self.assertTrue(K.earlier_missing(moved, {"e": "2026-07-02"}))
        self.assertFalse(K.earlier_missing(later, {"e": "2020-01-02"}))
        self.assertFalse(K.earlier_missing(moved, {"l": "2021-12-11"}))


class Daily(unittest.TestCase):
    def run_days(self, idx, now, answers):
        asked, data = [], {}

        def fetch(m, d):
            asked.append((m, d.isoformat()))
            a = answers.get((m, d.isoformat()))
            if isinstance(a, Exception):
                raise a
            return a
        changed = K.update_days(idx, data, {"2330", "6488", "7777"}, now, fetch)
        return asked, data, changed

    def test_final_only_in_the_evening(self):
        row = {"2330": ["台積電", [1, 2, 1, 2, 3]], "9999": ["不在站上", [1, 2, 1, 2, 3]]}
        idx = {"done": {f"2026-12-{d}": "loe" for d in (18, 21, 22, 23, 24)} | {"2026-12-25": "-"}}
        asked, data, n = self.run_days(idx, datetime(2026, 12, 28, 14, 40), {("l", "2026-12-28"): row})
        self.assertEqual(asked, [(m, "2026-12-28") for m in "loe"])
        self.assertEqual(data, {"2026": {"2330": {"2026-12-28": ("l", [1, 2, 1, 2, 3])}}})
        self.assertNotIn("2026-12-28", idx["done"])          # 下午查到的還會再查
        asked, _, _ = self.run_days(idx, datetime(2026, 12, 28, 19, 25), {("l", "2026-12-28"): row, ("o", "2026-12-28"): K.Unexpected("x")})
        self.assertEqual(idx["done"]["2026-12-28"], "l")
        asked, _, _ = self.run_days(idx, datetime(2026, 12, 28, 20, 30), {("o", "2026-12-28"): row, ("e", "2026-12-28"): row})
        self.assertEqual(asked, [("o", "2026-12-28"), ("e", "2026-12-28")])
        self.assertEqual(idx["done"]["2026-12-28"], "loe")

    def test_holiday_is_closed_only_when_every_market_is_empty(self):
        idx = {"done": {}}
        self.run_days(idx, datetime(2027, 1, 4, 19, 0), {("e", "2027-01-01"): K.Unexpected("522")})
        self.assertNotIn("2027-01-01", idx["done"])
        self.assertEqual(idx["done"]["2026-12-31"], "-")
        self.assertNotIn("2027-01-04", idx["done"])          # 今天沒資料不能當休市


class Old(unittest.TestCase):
    def test_targets(self):
        first = {"5347": ("2007-07-02", "o"), "2330": ("2004-02-11", "l"), "6176": ("2004-11-08", "l"),
                 "6500": ("2007-01-02", "e"), "8000": ("2012-01-02", "o")}
        self.assertEqual(K.old_targets(first), {"5347": "2007-07", "6176": "2004-11"})
        self.assertEqual(K.old_targets({"1582": ("2007-01-02", "e")}), {"1582": "2007-07"})  # 興櫃轉上櫃的也要往前補

    def test_walk_back_stops_after_four_empty_months_and_resumes(self):
        class Fake:
            asked = []

            def month(self, code, d):
                self.asked.append(d.isoformat()[:7])
                return {d.isoformat(): [1, 1, 1, 1, 1]} if d.isoformat() in ("2004-03-01", "2003-12-01") else {}
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "6176.json"
            self.assertFalse(K.walk_back(Fake().month, "6176", p, "2004-04", -1))
            self.assertTrue(K.walk_back(Fake().month, "6176", p, "2004-04", float("inf")))
            doc = json.loads(p.read_text())
        self.assertEqual(Fake.asked, ["2004-04", "2004-03", "2004-02", "2004-01", "2003-12", "2003-11", "2003-10", "2003-09", "2003-08"])
        self.assertEqual((doc["next"], sorted(doc["rows"])), (None, ["2003-12-01", "2004-03-01"]))

    def test_walk_back_crosses_long_halt_until_listing_month(self):
        have = ("2003-11-01", "2002-11-01")
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "5011.json"
            month = lambda code, d: {d.isoformat(): [1, 1, 1, 1, 1]} if d.isoformat() in have else {}
            self.assertTrue(K.walk_back(month, "5011", p, "2003-11", float("inf"), "2002-10"))
            self.assertEqual(sorted(json.loads(p.read_text())["rows"]), ["2002-11-01", "2003-11-01"])


if __name__ == "__main__":
    unittest.main()
