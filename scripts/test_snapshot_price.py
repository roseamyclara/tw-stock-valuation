"""當天沒有成交價的個股，以及轉市場的個股。不連網。"""
import unittest
from datetime import date
from unittest import mock

import build_snapshot as B
from build_records import price_records

DAY = date(2026, 12, 28)


def files(last, shares=None):
    def read(path, default=None):
        return {"last.json": {"p": last}, "shares.json": {"s": shares or {}}}.get(path.name, default)
    return mock.patch.object(B, "read_json", read)


def stock(price, name="測試", shares=1000):
    out = {}
    B.merge(out, "listed", {"1423": {"name": name, "shares": shares}}, {"1423": {"price": price}}, {}, {})
    return out


class LastPriceTests(unittest.TestCase):
    def fill(self, price, last, shares=None, **kw):
        out = stock(price, **kw)
        with files({"1423": last} if last else {}, shares):
            B.fill_last_price(out, DAY)
        return out["1423"]

    def test_zero_uses_last_trade_with_its_day(self):
        s = self.fill(0.0, ["2026-12-24", 3375])
        self.assertEqual((s["p"], s["pd"], s["cap"]), (33.75, "2026-12-24", 33750))

    def test_traded_today_is_untouched(self):
        s = self.fill(40.0, ["2026-12-24", 3375])
        self.assertEqual((s["p"], s["cap"]), (40.0, 40000))
        self.assertNotIn("pd", s)

    def test_never_shows_zero(self):
        self.assertIsNone(self.fill(0.0, None)["p"])

    def test_same_day_price_needs_no_mark(self):
        self.assertNotIn("pd", self.fill(None, ["2026-12-28", 3375]))

    def test_no_market_cap_when_price_and_shares_do_not_match(self):
        self.assertIsNone(self.fill(None, ["2026-04-02", 554])["cap"])                       # 長期停牌
        self.assertIsNone(self.fill(None, ["2026-12-24", 600], name="泰金寶-DR")["cap"])      # 存託憑證
        since = (date(2026, 12, 25) - date(1970, 1, 1)).days
        self.assertIsNone(self.fill(None, ["2026-12-24", 600], {"1423": [since - 900, 100, 900, -50]})["cap"])  # 減資
        self.assertIsNotNone(self.fill(None, ["2026-12-24", 600], {"1423": [since - 900, 100, 800, -50]})["cap"])

    def test_old_price_is_not_a_record_today(self):
        days = [f"2026-12-{d:02d}" for d in (22, 23, 24)]
        month_end = {"1": [(f"20{y}-{m:02d}", 10.0, None) for y in range(10, 27) for m in range(1, 13)][:200]}
        args = (month_end, {}, days, {"1": [10, 10, 5]}, "2026-12-28")
        self.assertEqual(len(price_records({"1": {"p": 5.0}}, *args)[1]), 1)
        self.assertEqual(price_records({"1": {"p": 5.0, "pd": "2026-12-24"}}, *args), ([], []))


class TransferTests(unittest.TestCase):
    def test_new_market_wins_and_keeps_newer_revenue(self):
        out = {}
        B.merge(out, "otc", {"7856": {"name": "漢測", "shares": 10}}, {"7856": {"price": 1425.0}}, {}, {})
        rev = {"7856": {"ym": "11508", "month": 5, "industry": "半導體業"}}
        B.merge(out, "esb", {}, {}, rev, {})
        s = out["7856"]
        self.assertEqual((s["m"], s["p"], s["i"], s["_rev"]["ym"]), ("otc", 1425.0, "半導體業", "11508"))
        B.merge(out, "esb", {}, {}, {"7856": {"ym": "11507", "month": 4}}, {})
        self.assertEqual(out["7856"]["_rev"]["ym"], "11508")

    def test_quoted_market_replaces_unquoted_one(self):
        out = {}
        B.merge(out, "listed", {}, {}, {"1234": {"ym": "11511", "month": 1}}, {})
        B.merge(out, "otc", {}, {"1234": {"price": 20.0}}, {}, {})
        self.assertEqual((out["1234"]["m"], out["1234"]["p"]), ("otc", 20.0))


if __name__ == "__main__":
    unittest.main()
