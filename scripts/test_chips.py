"""chips.py 的解析、壓縮格式、整理與每日更新。樣本都是官方頁面的實際數字。"""
import json
import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import chips
import kline as K

T86_NEW = ["證券代號", "證券名稱", "外陸資買進股數(不含外資自營商)", "外陸資賣出股數(不含外資自營商)", "外陸資買賣超股數(不含外資自營商)",
           "外資自營商買進股數", "外資自營商賣出股數", "外資自營商買賣超股數", "投信買進股數", "投信賣出股數", "投信買賣超股數",
           "自營商買賣超股數", "自營商買進股數(自行買賣)", "自營商賣出股數(自行買賣)", "自營商買賣超股數(自行買賣)",
           "自營商買進股數(避險)", "自營商賣出股數(避險)", "自營商買賣超股數(避險)", "三大法人買賣超股數"]
T86_OLD = ["證券代號", "證券名稱", "外資買進股數", "外資賣出股數", "外資買賣超股數", "投信買進股數", "投信賣出股數", "投信買賣超股數",
           "自營商買賣超股數", "自營商買進股數", "自營商賣出股數", "三大法人買賣超股數"]
OTC_NEW = ["代號", "名稱"] + ["買進股數", "賣出股數", "買賣超股數"] * 7 + ["三大法人買賣超股數合計"]
OTC_OLD = ["代號", "名稱", "外資及陸資買股數", "外資及陸資賣股數", "外資及陸資淨買股數", "投信買進股數", "投信賣股數", "投信淨買股數", "自營淨買股數",
           "自營商(自行買賣)買股數", "自營商(自行買賣)賣股數", "自營商(自行買賣)淨買股數", "自營商(避險)買股數", "自營商(避險)賣股數", "自營商(避險)淨買股數", "三大法人買賣超股數"]
MARGIN_L = ["代號", "名稱", "買進", "賣出", "現金償還", "前日餘額", "今日餘額", "次一營業日限額", "買進", "賣出", "現券償還", "前日餘額", "今日餘額", "次一營業日限額", "資券互抵", "註記"]
MARGIN_O = ["代號", "名稱", "前資餘額(張)", "資買", "資賣", "現償", "資餘額", "資屬證金", "資使用率(%)", "資限額",
            "前券餘額(張)", "券賣", "券買", "券償", "券餘額", "券屬證金", "券使用率(%)", "券限額", "資券相抵(張)", "備註"]


def twse(day, fields, *rows):
    return json.dumps({"stat": "OK", "date": f"{day:%Y%m%d}", "fields": fields, "data": list(rows)})


def tables(day, *tabs):
    return json.dumps({"stat": "ok", "date": f"{day:%Y%m%d}", "tables": [{"fields": f, "data": d} for f, d in tabs]})


class Parse(unittest.TestCase):
    def test_listed_flows_across_formats(self):
        d = date(2026, 12, 29)
        row = ["2330", "台積電          ", "11,320,296", "11,974,839", "-654,543", "0", "0", "0", "694,336", "4,430", "689,906", "952,984",
               "687,900", "14,010", "673,890", "285,444", "6,350", "279,094", "988,347"]
        etf = ["00632R", "元大台灣50反1", *row[2:]]
        self.assertEqual(chips.parse_t86(twse(d, T86_NEW, row, etf), d), {"2330": [-654543, 689906, 952984]})
        d = date(2012, 5, 2)
        row = ["2330", "台積電", "38,841,300", "32,897,643", "5,943,657", "284,000", "272,000", "12,000", "731,000", "1,774,000", "1,043,000", "6,686,657"]
        self.assertEqual(chips.parse_t86(twse(d, T86_OLD, row), d), {"2330": [5943657, 12000, 731000]})

    def test_total_mismatch_means_wrong_columns(self):
        d = date(2012, 5, 2)
        rows = [[f"{n}", "x", "1", "0", "1", "0", "0", "0", "0", "0", "0", "5"] for n in range(2301, 2311)]
        with self.assertRaises(K.Unexpected):
            chips.parse_t86(twse(d, T86_OLD, *rows), d)

    def test_wrong_date_and_no_data(self):
        d = date(2026, 12, 29)
        with self.assertRaises(K.Unexpected):
            chips.parse_t86(twse(date(2026, 12, 28), T86_NEW, []), d)
        self.assertIsNone(chips.parse_t86(json.dumps({"stat": "很抱歉，沒有符合條件的資料!"}), d))
        self.assertIsNone(chips.parse_otc_flow(tables(d, (OTC_NEW, []), (None, [])), d))

    def test_early_summary_tables(self):
        d = date(2004, 12, 17)
        f = twse(d, ["", "證券代號", "證券名稱", "買進股數", "賣出股數", "買賣超股數"], [" ", "2330  ", "台積電", "29,325,000", "15,665,837", "13,659,163"])
        x = twse(d, ["證券代號", "證券名稱", "買進股數", "賣出股數", "買賣超股數"], ["2330  ", "台積電", "129,000", "2,190,000", "-2,061,000"])
        self.assertEqual(chips.parse_one(f, d), {"2330": 13659163})
        self.assertEqual(chips.parse_one(x, d), {"2330": -2061000})

    def test_otc_flows_across_formats(self):
        d = date(2026, 12, 29)
        row = ["5347", "世界", "6,300,231", "8,502,191", "-2,201,960", "0", "0", "0", "6,300,231", "8,502,191", "-2,201,960", "4,309,000", "5,000", "4,304,000",
               "22,407", "26,000", "-3,593", "187,345", "39,750", "147,595", "209,752", "65,750", "144,002", "2,246,042"]
        self.assertEqual(chips.parse_otc_flow(tables(d, (OTC_NEW, [row]), (None, [])), d), {"5347": [-2201960, 4304000, 144002]})
        d = date(2018, 1, 12)
        row = ["6488", "環球晶", "376,000", "345,300", "30,700", "28,000", "0", "28,000", "-25,000", "41,000", "31,000", "10,000", "23,000", "58,000", "-35,000", "33,700"]
        self.assertEqual(chips.parse_otc_flow(tables(d, (None, []), (OTC_OLD, [row])), d), {"6488": [30700, 28000, -25000]})

    def test_otc_flow_of_2008_keeps_its_own_dealer_column(self):
        d = date(2008, 1, 2)
        head = ["代號", "名稱", "外資及陸資買股數", "外資及陸資賣股數", "外資及陸資淨買股數", "投信買進股數", "投信賣股數", "投信淨買股數", "自營商買股數", "自營商賣股數", "自營商淨買股數", "三大法人買賣超股數"]
        row = ["5347", "世界", "2,018,000", "8,380,969", "-6,362,969", "0", "518,613", "-518,613", "400,000", "0", "400,000", "-6,481,582"]
        self.assertEqual(chips.parse_otc_flow(tables(d, (head, [row])), d), {"5347": [-6362969, -518613, 400000]})

    def test_otc_history_pages(self):
        cell = lambda *v: "<tr>" + "".join(f"<TD nowrap class='x'>{x}</TD>" for x in v) + "</tr>"  # noqa: E731
        d = date(2007, 4, 20)
        text = ("<tr> <td class='table-title' colspan='12'>96年04月20日&nbsp;&nbsp;三大法人日交易資訊</td></tr>"
                + cell("代號", "名稱", "外資買<br>股數", "外資賣<br>股數", "外資淨<br>買股數", "投信買<br>進股數", "投信賣<br>股數", "投信淨<br>買股數",
                       "自營商<br>買股數", "自營商<br>賣股數", "自營淨<br>買股數", "三大法人<br>買賣超股數")
                + cell("5347   ", "世界    ", "954,000", "1,742,000", "-788,000", "0", "23,000", "-23,000", "20,000", "100,000", "-80,000", "-891,000"))
        self.assertEqual(chips.parse_otc_flow_page(text, d), {"5347": [-788000, -23000, -80000]})
        glued = text.removesuffix("</TD></tr>") + "\r\n<script>(function(){var a='<tr><td>1';})();</script></body></html>"
        self.assertEqual(chips.parse_otc_flow_page(glued, d), {"5347": [-788000, -23000, -80000]})     # 檔尾被塞程式碼
        self.assertIsNone(chips.parse_otc_flow_page("<html>查無資料</html>", d))
        d = date(2006, 12, 29)
        text = (cell("單位：張 ", " 951229  ")
                + cell("5347", "世界", "9,312", "2,545", "2,752", "10", "9,095", "(1,305)", "412,116", "587", "123", "10", "0", "700", "(100)", "1,169", "&nbsp;"))
        self.assertEqual(chips.parse_otc_margin_page(text, d), {"5347": [9095, 700]})
        text = cell("920801") + cell("4106", "雃博", "254", "53", "21", "5", "281", "10,150", "3", "0", "3", "0", "0")
        self.assertEqual(chips.parse_otc_margin_page(text, date(2003, 8, 1)), {"4106": [281, 0]})

    def test_margin(self):
        d = date(2004, 2, 11)
        text = tables(d, (["項目", "買進", "賣出", "現金(券)償還", "前日餘額", "今日餘額"], [["融資(交易單位)", "1", "1", "1", "1", "1"]]),
                      (MARGIN_L, [["2330", "台積電", "1,544", "1,651", "29", "80,235", "80,099", "5,066,654", "51", "181", "16", "2,737", "2,851", "5,066,654", "107", " "]]))
        self.assertEqual(chips.parse_listed_margin(text, d), {"2330": [80099, 2851]})
        d = date(2007, 1, 3)
        text = tables(d, (MARGIN_O, [["5347  ", "世界", "9,104", "205", "971", "0", "8,338", "1,170", "2.02", "412,116", "707", "63", "1", "75", "694", "100", "0.16", "412,116", "412,116", "38"]]))
        self.assertEqual(chips.parse_otc_margin(text, d), {"5347": [8338, 694]})

    def test_early_day_needs_all_three_tables(self):
        class Fake:
            def __init__(self, got): self.got = got
            def get(self, url, parse): return next(v for k, v in self.got.items() if k in url)
        d = date(2005, 1, 3)
        self.assertEqual(chips.fetch_day(Fake({"TWT38U": {"2330": 5}, "TWT44U": {"1101": 2}, "TWT43U": {"2330": -1}}), "lf", d),
                         {"1101": [0, 2, 0], "2330": [5, 0, -1]})
        with self.assertRaises(K.Unexpected):
            chips.fetch_day(Fake({"TWT38U": None, "TWT44U": {"1101": 2}, "TWT43U": None}), "lf", d)
        self.assertIsNone(chips.fetch_day(Fake({"TWT38U": None, "TWT44U": None, "TWT43U": None}), "lf", d))


class Format(unittest.TestCase):
    def test_pack(self):
        v = [12, -3, 0, 0, None, 0, None, None, 7]
        self.assertEqual(chips.pack(v), "+12-3z2xzx2+7")
        self.assertEqual(chips.unpack(chips.pack(v)), v)
        self.assertEqual(chips.unpack(""), [])

    def test_lots_round_half_away_from_zero(self):
        self.assertEqual([chips.lots(x) for x in (499, 500, -499, -500, -2201960, 1500)], [0, 1, 0, -1, -2202, 2])

    def test_roundtrip(self):
        rnd = random.Random(1)
        rows, d = {}, date(2019, 12, 2)
        for _ in range(600):
            d += timedelta(days=rnd.choice([1, 1, 1, 3, 4, 11]))
            rows[d.isoformat()] = [rnd.choice([0, 0, None, 5, -1200]) for _ in range(3)] + rnd.choice([[None, None], [rnd.randint(0, 99999), 0]])
        self.assertEqual(chips.decode(chips.encode(rows)), rows)

    def test_year_files_only_rewritten_when_changed(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t)
            data = {"2330": {"2026-12-29": [-655, 690, 953, 27238, 16]}, "6696": {}}
            ver = chips.write_year("2026", data, out)
            self.assertEqual(list(ver), ["2026/23"])
            self.assertEqual(chips.read_year("2026", out), {"2330": data["2330"]})
            p = out / "y/2026/23.json"
            before = p.stat().st_mtime_ns
            self.assertEqual(chips.write_year("2026", data, out), ver)
            self.assertEqual(p.stat().st_mtime_ns, before)


class Build(unittest.TestCase):
    def rows(self, days, **kw):
        covered = {k: set(kw.get("covered", {}).get(k, ())) for k in chips.START}
        return chips.stock_rows(days, {"l": kw.get("lf", {}), "o": kw.get("of", {})}, {"l": kw.get("lm", {}), "o": kw.get("om", {})}, covered)

    def test_absent_from_flow_table_is_zero_but_uncovered_is_empty(self):
        got = self.rows({"2004-12-16": "l", "2004-12-17": "l", "2004-12-20": "l"}, covered={"lf": ["2004-12-17", "2004-12-20"]},
                        lf={"2004-12-20": [1600, 0, -400]}, lm={"2004-12-16": [10, 2]})
        self.assertEqual(got, {"2004-12-16": [None, None, None, 10, 2], "2004-12-17": [0, 0, 0, None, None], "2004-12-20": [2, 0, 0, None, None]})

    def test_emerging_days_are_left_out_and_moves_follow_the_market(self):
        got = self.rows({"2026-06-04": "e", "2026-06-05": "o", "2026-06-08": "l"},
                        covered={"lf": ["2026-06-04", "2026-06-05", "2026-06-08"], "of": ["2026-06-04", "2026-06-05", "2026-06-08"]},
                        of={"2026-06-05": [3000, 0, 0]}, lf={"2026-06-08": [0, 4000, 0]})
        self.assertEqual(got, {"2026-06-05": [3, 0, 0, None, None], "2026-06-08": [0, 4, 0, None, None]})

    def test_margin_kept_on_days_without_trades_but_not_before_the_first_price(self):
        got = self.rows({"2020-01-02": "l", "2020-01-06": "l"}, covered={"lf": ["2020-01-02", "2020-01-03", "2020-01-06"]},
                        lm={"2010-01-04": [9, 9], "2020-01-02": [5, 0], "2020-01-03": [6, 0], "2020-01-06": [6, 1]})
        self.assertEqual(list(got), ["2020-01-02", "2020-01-03", "2020-01-06"])
        self.assertEqual(got["2020-01-03"], [0, 0, 0, 6, 0])


    def test_unfinished_history_is_flagged(self):
        self.assertTrue(chips._late("2026-01-16", "2004-12-17"))
        self.assertTrue(chips._late("", "2004-12-17"))
        self.assertFalse(chips._late("2004-06-01", "2004-06-01"))


class Daily(unittest.TestCase):
    MARKETS = {"2330": "l", "5347": "o", "6696": "e"}

    def run_days(self, idx, data, now, answers, days=("2026-12-28", "2026-12-29")):
        asked = []

        def fetch(key, d):
            asked.append(f"{key} {d}")
            got = answers.get((key, d.isoformat()))
            if isinstance(got, Exception):
                raise got
            return got
        n = chips.update_days(idx, data, lambda iso: self.MARKETS if iso in days else {}, now, fetch)
        return n, asked

    def index(self):
        return {"asOf": {"f": "2026-12-28", "m": "2026-12-28"}, "done": {"2026-12-28": "lf,lm,of,om"}}

    def test_flows_come_first_and_margin_in_the_evening(self):
        idx, data = self.index(), {}
        flows = {("lf", "2026-12-29"): {"2330": [-654543, 689906, 952984]}, ("of", "2026-12-29"): {}}
        n, asked = self.run_days(idx, data, datetime(2026, 12, 29, 16, 40), flows)
        self.assertEqual((n, asked), (1, ["lf 2026-12-29", "lm 2026-12-29", "of 2026-12-29", "om 2026-12-29"]))
        self.assertEqual(data["2026"], {"2330": {"2026-12-29": [-655, 690, 953, None, None]}})
        self.assertEqual((idx["asOf"], "2026-12-29" in idx["done"]), ({"f": "2026-12-29", "m": "2026-12-28"}, False))
        margin = flows | {("of", "2026-12-29"): {"5347": [1000, 0, 0]}, ("lm", "2026-12-29"): {"2330": [27238, 16]}, ("om", "2026-12-29"): K.Unexpected("x")}
        self.run_days(idx, data, datetime(2026, 12, 29, 22, 5), margin)
        self.assertEqual(data["2026"]["2330"]["2026-12-29"], [-655, 690, 953, 27238, 16])
        self.assertEqual(data["2026"]["5347"]["2026-12-29"], [1, 0, 0, None, None])
        self.assertEqual(idx["done"]["2026-12-29"], "lf,lm,of")
        _, asked = self.run_days(idx, data, datetime(2026, 12, 29, 23, 4), margin)
        self.assertEqual(asked, ["om 2026-12-29"])      # 當晚定案的表，同一晚不再查
        # 隔天再查一次：官方修正過的數字要換掉；清晨查到的還不算，8 點後查過才停
        fixed = margin | {("lf", "2026-12-29"): {"2330": [-654543, 700906, 952984]}, ("om", "2026-12-29"): {"5347": [7000, 50]}}
        _, asked = self.run_days(idx, data, datetime(2026, 12, 30, 2, 35), fixed)
        self.assertEqual(asked, ["lf 2026-12-29", "lm 2026-12-29", "of 2026-12-29", "om 2026-12-29"])
        self.assertEqual(data["2026"]["2330"]["2026-12-29"], [-655, 701, 953, 27238, 16])
        self.assertEqual(data["2026"]["5347"]["2026-12-29"], [1, 0, 0, 7000, 50])
        broken = fixed | {("lf", "2026-12-29"): K.Unexpected("x")}
        self.assertEqual(len(self.run_days(idx, data, datetime(2026, 12, 30, 13, 40), broken)[1]), 4)
        self.assertEqual(idx["again"], {"2026-12-29": "lf"})        # 沒查到的下次再查，數字先留著
        self.assertEqual(data["2026"]["2330"]["2026-12-29"], [-655, 701, 953, 27238, 16])
        self.assertEqual(self.run_days(idx, data, datetime(2026, 12, 30, 14, 40), fixed)[1], ["lf 2026-12-29"])
        self.assertEqual(self.run_days(idx, data, datetime(2026, 12, 30, 15, 40), fixed)[1], [])
        self.assertEqual((idx["again"], idx["done"]["2026-12-29"]), ({}, "lf,lm,of,om"))

    def test_listed_without_trades_is_zero_and_emerging_untouched(self):
        idx, data = self.index(), {"2026": {}}
        self.run_days(idx, data, datetime(2026, 12, 29, 19, 25), {("lf", "2026-12-29"): {"1101": [1, 1, 1]}})
        self.assertEqual(data["2026"], {"2330": {"2026-12-29": [0, 0, 0, None, None]}})


if __name__ == "__main__":
    unittest.main()
