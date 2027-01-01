"""美股 ETF：分類、槓桿判斷、分割還原與輸出資料的檢查。"""
import json
import unittest
from datetime import date

import us_etf_categories as C
import us_etf_prices as P
import us_etf_raw as raw
from us_etf_category_notes import NOTES
from util import DATA_DIR

ETF = DATA_DIR / "us" / "etf"


class Rules(unittest.TestCase):
    def test_leverage(self):
        for name, want in {
            "ProShares UltraPro QQQ": 3, "ProShares UltraPro Short QQQ": -3, "ProShares UltraShort Gold": -2, "ProShares Ultra Gold": 2,
            "ProShares Short MSCI EAFE": -1, "Direxion Daily S&P Biotech Bear 3X ETF": -3, "T-Rex 2X Inverse MSTR Daily Target ETF": -2,
            "Tradr 1X Short Innovation Daily ETF": -1, "GraniteShares 1.25x Long TSLA Daily ETF": 1.25,
            "ProShares Ultra VIX Short Term Futures ETF": 1.5, "ProShares Short VIX Short Term Futures ETF": -0.5, "ProShares UltraShort Bitcoin ETF": -2,
            "MicroSectors U.S. Big Banks -3 Inverse Leveraged ETNs": -3,
        }.items():
            self.assertEqual(C.leverage(name), want, name)
        for name in ("Vanguard Short-Term Bond ETF", "PIMCO Ultra Short Government Active Exchange-Traded Fund", "Invesco QQQ Trust, Series 1",
                     "The Future Fund Long/Short ETF", "Global X 1-3 Month T-Bill ETF", "3D Printing ETF (The)", "iShares Short Treasury Bond ETF",
                     "F/m Ultrashort Treasury Inflation-Protected Security (TIPS) ETF", "F/m Accumulator Ultrashort Treasury Fund"):
            self.assertIsNone(C.leverage(name), name)

    def test_single_stock(self):
        self.assertTrue(C.single_stock("Direxion Daily NVDA Bull 2X ETF"))
        self.assertFalse(C.single_stock("Direxion Daily Semiconductor Bull 3X ETF"))
        self.assertFalse(C.single_stock("iShares Biotechnology ETF"))

    def test_categories(self):
        def has(name, leaf):
            return leaf in {c for _, c in C.classify(name)}
        self.assertTrue(has("iShares Biotechnology ETF", "生技綜合"))
        self.assertFalse(has("iShares Biotechnology ETF", "科技綜合"))
        self.assertTrue(has("Defiance Quantum ETF", "量子運算"))
        self.assertTrue(has("REX Drone ETF", "無人機"))
        self.assertTrue(has("iShares U.S. Real Estate ETF", "REITs 綜合"))
        self.assertFalse(has("iShares MSCI All Country Asia ex Japan ETF", "日本"))
        self.assertFalse(has("ProShares UltraShort Bitcoin ETF", "短天期國庫券與現金"))
        self.assertTrue(has("F/m Accumulator Ultrashort Treasury Fund", "短天期國庫券與現金"))
        self.assertFalse(has("VanEck Video Gaming and eSports ETF", "海運與航運"))

    def test_exclusions_in_strategy_do_not_count(self):
        text = "The Index excludes companies involved in cannabis companies. It also excludes cannabis companies."
        self.assertNotIn("大麻", {c for _, c in C.classify("Plain Values ETF", text)})

    def test_every_category_has_a_note(self):
        self.assertEqual([c for _, c, *_ in C.RULES if c not in NOTES], [])


class Prices(unittest.TestCase):
    def test_calendar(self):
        days = P.trading_days("2026-11-20", "2026-12-31")
        self.assertNotIn("2026-11-26", days)   # 感恩節
        self.assertIn("2026-11-27", days)
        self.assertNotIn("2026-12-25", days)
        self.assertNotIn("2025-04-18", P.trading_days("2025-04-14", "2025-04-21"))   # 耶穌受難日
        self.assertEqual(len(P.trading_days("2024-01-01", "2024-12-31")), 252)
        self.assertEqual(len(P.trading_days("2025-01-01", "2025-12-31")), 250)

    def rows(self, ps, cusips=None):
        days = P.trading_days("2026-03-02", "2026-06-30")
        return [(d, p, (cusips or ["A"] * len(ps))[i]) for i, (d, p) in enumerate(zip(days, ps))]

    def test_forward_split_and_adjust(self):
        rows = self.rows([100, 101, 50.6, 51])
        sp, un = P.splits(rows, {}, None)
        self.assertEqual((len(sp), sp[0][1], un), (1, 0.5, []))
        adj = [p for _, p in P.adjust(rows, sp)]
        self.assertAlmostEqual(adj[0], 50)

    def test_reverse_split_needs_new_cusip_for_single_stock_leverage(self):
        sp, _ = P.splits(self.rows([2, 2.1, 20.5], ["A", "A", "B"]), {}, 2.0, True)
        self.assertEqual(sp[0][1], 10)

    def test_real_crash_is_not_a_split(self):
        rows = self.rows([10, 10.2, 5.8, 5.9])
        sp, un = P.splits(rows, {}, 2.0, True)
        self.assertEqual((sp, un), ([], []))
        sp, un = P.splits(self.rows([10, 10.2, 5.1, 5.2]), {}, 2.0, True)   # 剛好一半：分不清就列斷層
        self.assertEqual((sp, len(un)), ([], 1))

    def test_bad_ticks_are_dropped(self):
        rows = self.rows([80, 81, 1.0, 80.5, 82])
        self.assertEqual([p for _, p, _ in P.clean(rows)], [80, 81, 80.5, 82])
        rows = self.rows([25, 84, 84.5, 85])
        self.assertEqual(P.clean(rows)[0][1], 84)


class Filing(unittest.TestCase):
    def test_parse_nport(self):
        x = ('<repPdDate>2026-10-31</repPdDate><netAssets>100.5</netAssets><monthlyTotReturn classId="C1" rtn1="1.1" rtn2="N/A" rtn3="-3"/>'
             '<invstOrSec><name>A &amp; B</name><title>t</title><cusip>1</cusip><identifiers><isin value="US1"/></identifiers><pctVal>5.5</pctVal>'
             '<payoffProfile>Short</payoffProfile><assetCat>EC</assetCat><invCountry>US</invCountry></invstOrSec>')
        got = raw.parse_nport(x)
        self.assertEqual(got["h"][0]["n"], "A & B")
        self.assertEqual(got["h"][0]["pf"], "Short")
        self.assertEqual(got["ret"]["C1"], {"2026-08": 1.1, "2026-10": -3.0})


@unittest.skipUnless((ETF / "index.json").exists(), "還沒有資料")
class Output(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ix = json.loads((ETF / "index.json").read_text())

    def test_index(self):
        ix = self.ix
        self.assertGreater(len(ix["etfs"]), 4000)
        self.assertEqual(len({e["t"] for e in ix["etfs"]}), len(ix["etfs"]))      # 混合排名每檔只算一次
        for e in ix["etfs"]:
            self.assertTrue(e["c"], e["t"])
            self.assertEqual(len(set(e["c"])), len(e["c"]), e["t"])
            self.assertLess(max(e["c"]), len(ix["cats"]))
        self.assertEqual(ix["days"][-1], ix["to"])
        date.fromisoformat(ix["to"])

    def test_price_files(self):
        for m in self.ix["months"]:
            f = json.loads((ETF / "px" / f"{m}.json").read_text())
            self.assertTrue(all(d.startswith(m) for d in f["d"]) and f["d"] == sorted(f["d"]))
            self.assertTrue(all(len(v) == len(f["d"]) for v in f["p"].values()), m)
            self.assertTrue(all(p is None or p > 0 for v in f["p"].values() for p in v), m)

    def test_details_and_profiles(self):
        co = json.loads((ETF / "co.json").read_text())
        for p in sorted((ETF / "d").glob("*.json")):
            for t, d in json.loads(p.read_text()).items():
                self.assertEqual(t[:2], p.stem)
                self.assertLessEqual(len(d.get("h", [])), 10)
        for k, v in co.items():
            self.assertTrue(v.get("do"), k)
            self.assertTrue(v.get("src"), k)
            for s in v["src"]:
                self.assertTrue(s[1].startswith("https://"), k)
                date.fromisoformat(s[2])


if __name__ == "__main__":
    unittest.main()
