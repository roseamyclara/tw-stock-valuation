"""營收與財報條件：解析、年增率、近 12 個月與近四季。python -m unittest test_conditions"""
import unittest

import conditions as C
import kline as K

HEAD = "出表日期,資料年月,公司代號,公司名稱,產業別,營業收入-當月營收,營業收入-上月營收,營業收入-去年當月營收,營業收入-上月比較增減(%),營業收入-去年同月增減(%),累計營業收入-當月累計營收,累計營業收入-去年累計營收,累計營業收入-前期比較增減(%),備註"


def income(rows: str, season="三", unit="新台幣仟元") -> str:
    head = "".join(f"<th>{h}</th>" for h in ("公司<br>代號", "公司名稱", "營業收入", "本期淨利（淨損）", "淨利（淨損）歸屬於母公司業主", "基本每股盈餘（元）"))
    return f"<p>上市公司第{season}季資料 單位：{unit}</p><table><tr>{head}</tr>{rows}</table>"


class Parse(unittest.TestCase):
    def test_revenue(self):
        t = "\ufeff" + HEAD + '\n"115/12/27","115/11","2330","台積電","半導體業","561906541","586700000","343613802","-4.2","63.52851303685409","5047523834","3474050704","45.29","-"\n'
        self.assertEqual(C.parse_revenue(t, 2026, 11)["2330"], [561906541, 343613802, 5047523834, 3474050704, 63.52851303685409, 45.29])
        with self.assertRaises(K.Unexpected):
            C.parse_revenue(t, 2026, 10)
        with self.assertRaises(K.Unexpected):
            C.parse_revenue("<html>維護中</html>", 2026, 10)

    def test_income(self):
        row = "<tr><td>1101</td><td>台泥</td><td>1,000</td><td>(5)</td><td>--</td><td>0.38</td></tr>"
        self.assertEqual(C.parse_income(income(row), 2026, 3), {"1101": [None, C.num("(5)"), 0.38, 1000.0]})
        for bad in (income(row, season="二"), income(row, unit="美金"), income("")):
            with self.assertRaises(K.Unexpected):
                C.parse_income(bad, 2026, 3)
        self.assertEqual(C.parse_income("<h3>查詢無資料</h3>", 2026, 3), {})


class Rows(unittest.TestCase):
    def test_net_growth(self):
        g = C.net_growth
        self.assertEqual(g(150, 100), (50.0, 0))
        self.assertEqual(g(0, 100), (-100.0, 0))
        self.assertEqual([g(5, -3)[1], g(-1, -3)[1], g(-9, -3)[1], g(-1, 3)[1], g(4, 0)[1]], [1, 2, 3, 4, 5])
        self.assertEqual([C.WHY[i] for i in (1, 2, 3, 4)], ["轉盈", "虧損縮小", "虧損擴大", "轉虧"])
        self.assertEqual(g(None, 3), (None, 0))

    def test_rev(self):
        doc = {"1": [10, 8, 30, 20, 25.0, 50.0], "2": [10, 0, 30, 0, 999.0, 999.0], "3": [None, 1, 2, 3, 4, 5]}
        months = {"1": [10] * 12, "2": [10] * 11 + [None]}
        self.assertEqual(C.rev_rows(doc, months.get), {"1": [10, 25.0, 50.0, 120], "2": [10, None, None, None]})

    def test_fin(self):
        rows = C.fin_rows(3, {"1": 90, "2": -5}, {"1": 60, "2": 10}, {"1": 100}, {"1": 30, "3": 20}, {"1": 20})
        self.assertEqual(rows["1"], [90, 130, 50.0, 0, 50.0])    # 90 + 100 − 60
        self.assertEqual(rows["2"], [-5, None, None, 4, None])   # 沒有去年全年，湊不齊近四季
        self.assertNotIn("3", rows)                              # 什麼都算不出來就不列
        self.assertEqual(C.fin_rows(4, {"1": 90}, {"1": 60}, {}, {}, {})["1"][:2], [90, 90])

    def test_back(self):
        self.assertEqual([C.back(2026, 1, 1), C.back(2026, 12, 12), C.back(2026, 3, 0)], ["2025-12", "2025-12", "2026-03"])


if __name__ == "__main__":
    unittest.main()
