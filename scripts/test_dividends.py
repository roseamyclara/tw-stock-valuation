"""股利與減資的解析、合併規則（scripts/dividends.py）。範例取自官方報表的實際內容。"""
import unittest

import dividends as D

HEAD = [["公司代號", "公司名稱", "股利所屬期間", "權利分派基準日", "股票股利", "股票股利", "股票股利", "現金股利", "現金股利", "現金股利", "現金股利", "現金股利",
         "現金增資總股數(股)", "現金增資認股比率(%)", "現金增資認購價(元/股)", "參加分派總股數", "公告日期", "公告時間", "普通股每股面額"],
        ["公司代號", "公司名稱", "股利所屬期間", "權利分派基準日", "盈餘轉增資配股(元/股)", "法定盈餘公積、資本公積轉增資配股(元/股)", "除權交易日",
         "盈餘分配之股東現金股利(元/股)", "法定盈餘公積、資本公積發放之現金(元/股)", "特別股配發現金股利(元/股)", "除息交易日", "現金股利發放日",
         "現金增資總股數(股)", "現金增資認股比率(%)", "現金增資認購價(元/股)", "參加分派總股數", "公告日期", "公告時間", "普通股每股面額"]]


def row(code, exd="", cash1="", cash2="", exr="", stk1="", stk2="", par="新台幣10.0000元", said="115/06/15"):
    return [code, "甲", "114年", "115/07/07", stk1, stk2, exr, cash1, cash2, "", exd, "", "", "", "", "1", said, "14:28:42", par]


yes = lambda m, d: True  # noqa: E731


class Parse(unittest.TestCase):
    def test_iso(self):
        self.assertEqual([D.iso(x) for x in ("115/07/01", "1150701", "115年07月01日", "97/01/10", "", "115/13/40")],
                         ["2026-07-01", "2026-07-01", "2026-07-01", "2008-01-10", None, None])

    def test_mops(self):
        got = D.read_mops(HEAD + [row("1101B", "115/07/01"), row("1101", "115/07/01", "", "0.8"),
                                  row("1240", "", "", "", "115/09/02", "0.5"), row("1101", "107/07/26", "1.5", "", "107/07/26", "1")])
        self.assertEqual([(x["c"], x["d"], x["cash"], x["stk"]) for x in got],
                         [("1101", "2026-07-01", 0.8, 0), ("1240", "2026-09-02", 0, 0.05), ("1101", "2018-07-26", 1.5, 0), ("1101", "2018-07-26", 0, 0.1)])

    def test_par(self):
        """每股配股元數要除以這家公司的面額"""
        self.assertEqual(D.read_mops(HEAD + [row("4763", "", "", "", "115/09/02", "0.1", par="新台幣1.0000元")])[0]["stk"], 0.1)
        self.assertEqual(D.read_mops(HEAD + [row("1336", "", "", "", "97/07/15", "0.1", par="無面額")])[0]["stk"], 0.01)

    def test_mops_columns_changed(self):
        with self.assertRaises(D.Unexpected):
            D.read_mops([["公司代號", "別的欄"], row("1101")])

    def test_html_spans(self):
        rows = D.parse_mops_html("<table><tr><th rowspan=2>公司代號</th><th colspan=2>股利</th></tr><tr><th>a</th><th>b</th></tr><tr><td>1101</td><td>1</td><td>2</td></tr></table>")
        self.assertEqual(rows, [["公司代號", "股利", "股利"], ["公司代號", "a", "b"], ["1101", "1", "2"]])
        self.assertEqual(D.parse_mops_html("<html>查無所需資料</html>"), [])

    def test_tpex_reduction(self):
        det = "<table><tr><th>每壹仟股換發新股票:</th><td>565.31945000&nbsp股</td></tr><tr><th>每股退還股款:</th><td>4.34680553&nbsp元/股</td></tr></table>"
        got = D.read_tpex_red([[["恢復買賣日期", "股票代號", "名稱", "最後交易日之收盤價格", "減資恢復買賣開始日參考價格", "詳細資料"],
                                ["1150630", "3152", "璟德", "208.00", "360.24", det]]])
        self.assertEqual(got, [{"c": "3152", "d": "2026-06-30", "ratio": 0.56531945, "refund": 4.34680553, "prev": 208.0, "ref": 360.24}])
        self.assertAlmostEqual((208 - 4.34680553) / 0.56531945, 360.24, 2)

    def test_twse_reduction_detail(self):
        """上市減資：東和 2026-01-12 每千股換 900 股、每股退 1 元，17.45 → 參考價 18.27"""
        head = ["恢復買賣日期", "股票代號", "名稱", "停止買賣前收盤價格", "恢復買賣參考價", "詳細資料"]
        det = {"stat": "OK", "fields": ["股票代號：", "股票名稱：", "停止買賣日期：", "每壹仟股換發新股票：", "每股退還股款：", "原股每股配發現金股利："],
               "data": [["1414  ", "東和", "114/12/31", "900.00000000 股", "1.000000 元/股", "0 元/股"]]}
        x, = D.read_twse_red([[head, ["115/01/12", "1414", "東和", "17.45", "18.27", "1414  ,20251230"]]], lambda c, d: det if (c, d) == ("1414", "20251230") else None)
        self.assertEqual((x["c"], x["d"], x["ratio"], x["refund"]), ("1414", "2026-01-12", 0.9, 1.0))
        self.assertAlmostEqual((x["prev"] - x["refund"]) / x["ratio"], x["ref"], 1)
        with self.assertRaises(D.Unexpected):
            D.read_red_detail({"fields": ["別的欄位"], "data": [["1"]]})

    def test_empty_exchange_answer(self):
        self.assertEqual(D.tables({"stat": "很抱歉，沒有符合條件的資料!"}), [])
        with self.assertRaises(D.Unexpected):
            D.tables({"stat": "系統忙線"})


class Settle(unittest.TestCase):
    def mops(self, *rows):
        return D.merge_mops(D.read_mops(HEAD + list(rows)))

    def test_official_confirms(self):
        ex = [{"c": "1101", "d": "2026-07-01", "prev": 24.05, "ref": 23.25, "kind": "息", "v": 0.8}]
        ev, doubt, _ = D.settle(self.mops(row("1101", "115/07/01", "", "0.8")), ex, [], lambda c, d: "l", yes)
        self.assertEqual(ev["1101"], {"2026-07-01": [0.8, 0.0, 0, 0]})
        self.assertFalse(doubt)

    def test_same_announcement_twice_counts_once(self):
        m = self.mops(row("1101", "115/07/01", "0.8"), row("1101", "115/07/01", "0.8", said="115/06/20"))
        self.assertEqual(m["1101"]["2026-07-01"]["cash"], 0.8)

    def test_corrected_amount_follows_reference_price(self):
        """更正公告留下兩筆金額：取和參考價相符的那筆，不相加"""
        ex = [{"c": "1101", "d": "2026-07-01", "prev": 100.0, "ref": 97.0, "kind": "息", "v": 3.0}]
        ev, _, _ = D.settle(self.mops(row("1101", "115/07/01", "2.9"), row("1101", "115/07/01", "3", said="115/06/20")), ex, [], lambda c, d: "l", yes)
        self.assertEqual(ev["1101"]["2026-07-01"][0], 3.0)

    def test_official_only(self):
        ex = [{"c": "2330", "d": "2026-09-17", "prev": 2000.0, "ref": 1994.0, "kind": "息", "v": 6.0}]
        ev, _, _ = D.settle({}, ex, [], lambda c, d: "l", yes)
        self.assertEqual(ev["2330"]["2026-09-17"][0], 6.0)

    def test_cancelled_or_moved(self):
        """上市櫃公告了但交易所那天沒有除權息：不採用；興櫃沒有計算結果表，照公告"""
        m = self.mops(row("1101", "115/07/01", "0.8"))
        self.assertEqual(dict(D.settle(m, [], [], lambda c, d: "l", yes)[0]), {})
        self.assertIn("1101", D.settle(m, [], [], lambda c, d: "e", yes)[0])
        self.assertIn("1101", D.settle(m, [], [], lambda c, d: "l", lambda m, d: False)[0])  # 那段期間沒有計算結果表可查

    def test_rights_issue_only(self):
        ex = [{"c": "5704", "d": "2026-01-05", "prev": 29.4, "ref": 26.89, "kind": "權", "v": 2.51, "cash": 0.0, "stk": 0.0}]
        ev, doubt, _ = D.settle({}, ex, [], lambda c, d: "o", yes)
        self.assertFalse(ev or doubt)

    def test_mismatch_is_flagged(self):
        ex = [{"c": "1101", "d": "2026-07-01", "prev": 100.0, "ref": 90.0, "kind": "權息", "v": 10.0}]
        ev, doubt, _ = D.settle({}, ex, [], lambda c, d: "l", yes)
        self.assertTrue(doubt["1101"])

    def test_reduction_ratio_from_reference(self):
        red = [{"c": "2380", "d": "2026-06-29", "ratio": 0, "refund": 0, "prev": 6.6, "ref": 23.86}]
        ev, _, _ = D.settle({}, [], red, lambda c, d: "l", yes)
        self.assertAlmostEqual(ev["2380"]["2026-06-29"][2], 6.6 / 23.86, 5)

    def test_dividend_during_reduction_halt(self):
        """中興電 2014：除息日 11/27 在減資停止買賣期間，計算結果表沒有；(19.6 − 0.8 − 1.25) ÷ 0.875 ＝ 20.05"""
        m = self.mops(row("1513", "103/11/27", "0.8"))
        red = [{"c": "1513", "d": "2014-12-10", "ratio": 0.875, "refund": 1.25, "prev": 19.6, "ref": 20.05}]
        ev, doubt, _ = D.settle(m, [], red, lambda c, d: "l", yes)
        self.assertEqual(ev["1513"], {"2014-11-27": [0.8, 0, 0, 0], "2014-12-10": [0, 0, 0.875, 1.25]})
        self.assertFalse(doubt)
        # 公告沒有、減資明細有寫的，補在恢復買賣那天；公告有的不重複算
        red[0]["cash"] = 0.8
        self.assertEqual(D.settle({}, [], red, lambda c, d: "l", yes)[0]["1513"], {"2014-12-10": [0.8, 0, 0.875, 1.25]})
        self.assertEqual(D.settle(m, [], red, lambda c, d: "l", yes)[0]["1513"]["2014-12-10"][0], 0)

    def test_pack(self):
        self.assertEqual(D.pack({"2026-07-01": [0.8, 0, 0, 0], "2020-01-01": [0, 0, 0.5, 1]}), [["2020-01-01", 0, 0, 0.5, 1], ["2026-07-01", 0.8]])


if __name__ == "__main__":
    unittest.main()
