"""股本：名單合併、單查、抓不完整時沿用舊檔。執行：python -m unittest test_capital"""
import unittest
from unittest.mock import patch

import capital as Q

L = [{"出表日期": "1151227", "公司代號": "1101", "普通股每股面額": "新台幣 10.0000元", "實收資本額": "77231817420", "特別股": "200000000"},
     {"出表日期": "1151227", "公司代號": "9110", "普通股每股面額": "0.01", "實收資本額": "38168000", "已發行普通股數或TDR原股發行股數": "907680000"},
     {"出表日期": "1151227", "公司代號": "000104", "實收資本額": "3000000000"},
     {"出表日期": "1151227", "公司代號": "1200", "實收資本額": ""}]
O = [{"Date": "1151228", "SecuritiesCompanyCode": "4804", "Paidin.Capital.NTDollars": "250000000"},
     {"Date": "1151228", "SecuritiesCompanyCode": "1101", "Paidin.Capital.NTDollars": "1"}]
R = [{"Date": "1151228", "SecuritiesCompanyCode": "6876", "ParValueOfCommonStock": "無面額", "Paidin.Capital.NTDollars": "1189416337"}]
LISTS = {"listed": ("L", 1), "otc": ("O", 1), "esb": ("R", 1), "public": ("P", 1)}
DATA = {"L": L, "O": O, "R": R, "P": []}
PAGE = ("<h2>公開資訊觀測站</h2> 本資料由 台揚 公司提供 <td>股票代號</td><td>2314</td><td>實收資本額</td>"
        "<td>&nbsp;1,085,964,220元</td><td>上市日期</td><td>79/08/08</td>")
CODES = ["1101", "2314", "4804", "6876", "9110"]


def run(codes, old=None, data=DATA, one=lambda c: 5):
    with patch.object(Q, "LISTS", LISTS), patch.object(Q, "log"):
        return Q.build(codes, old or {}, data.__getitem__, one, "2026-12-29")


class Test(unittest.TestCase):
    def test_list(self):
        rows, day = Q.parse_list(L)
        self.assertEqual(rows, {"1101": 77231817420, "9110": 38168000})   # 六碼代號、空白的不收；面額不影響
        self.assertEqual(day, "2026-12-27")

    def test_one(self):
        self.assertEqual(Q.parse_one(PAGE, "2314"), 1085964220)
        self.assertIsNone(Q.parse_one("公開資訊觀測站 該 1589 公開發行公司不繼續公開發行！", "1589"))
        for bad in ("查詢過於頻繁", PAGE.replace("2314", "2315"), PAGE.replace("1,085,964,220", "0")):
            with self.assertRaises(Q.C.K.Unexpected):
                Q.parse_one(bad, "2314")

    def test_build(self):
        doc = run(CODES + ["1589"], one=lambda c: None if c == "1589" else 1085964220)
        self.assertEqual(doc["d"], {"1101": 77231817420, "2314": 1085964220, "4804": 250000000, "6876": 1189416337, "9110": 38168000})
        self.assertEqual((doc["one"], doc["gone"], doc["asOf"]), (["2314"], ["1589"], "2026-12-27"))

    def test_one_failed_keeps_old(self):
        def boom(_):
            raise RuntimeError("x")
        doc = run(CODES + ["1589", "3659"], {"d": {"2314": 7}, "gone": ["1589"]}, one=boom)
        self.assertEqual((doc["d"]["2314"], doc["one"], doc["gone"]), (7, ["2314"], ["1589"]))
        self.assertNotIn("3659", doc["d"])

    def test_incomplete(self):
        with self.assertRaises(RuntimeError):
            run(CODES, data={**DATA, "O": []})
        with self.assertRaises(RuntimeError):
            run(["1101"], {"d": {str(i): 1 for i in range(100)}})
        with self.assertRaises(RuntimeError):
            run([str(5000 + i) for i in range(Q.MAX_ONE + 1)])


if __name__ == "__main__":
    unittest.main()
