"""自訂日期區間的收盤價月檔（離線）。執行：cd scripts && python -m unittest test_build_closes"""
import json
import tempfile
import unittest
from pathlib import Path

from build_closes import build, contiguous_history, load_stored

ROWS = [{"c": "1111", "m": "listed"}, {"c": "2222", "m": "otc"}, {"c": "3333", "m": "esb"}]


def quote(listed, otc):
    return {"listed": {c: [p, p, p] for c, p in listed.items()}, "otc": {c: [p, p, p] for c, p in otc.items()}}


class BuildClosesTest(unittest.TestCase):
    # 2026-12-01 是週二；11-30 週一、11-27 週五
    HISTORY = {
        "2023-12-01": quote({"1111": 1}, {}),            # 三年前的零星片段
        "2026-11-26": quote({"1111": 90, "0050": 7}, {"2222": 20}),
        "2026-11-27": quote({}, {}),                     # 查過、休市
        "2026-11-30": quote({"1111": 95}, {"2222": 21}),
        "2026-12-01": quote({"1111": 999}, {"2222": 999}),
    }
    PRICES = {"dates": ["2026-12-01", "2026-12-02"],
              "p": {"1111": [100, 120], "2222": [22, None], "3333": [50, 80]}}

    def test_contiguous_stops_at_missing_weekday(self):
        self.assertEqual(contiguous_history(self.HISTORY, "2026-12-01"), ["2026-11-30", "2026-11-26"])
        partial = {**self.HISTORY, "2026-11-27": {"listed": {}}}   # 上櫃還沒查到，不能當休市
        self.assertEqual(contiguous_history(partial, "2026-12-01"), ["2026-11-30"])

    def test_merge_sources_and_gaps(self):
        index, months = build({}, self.HISTORY, self.PRICES, ROWS, ["AI"])
        self.assertEqual(index["dates"], ["2026-11-26", "2026-11-30", "2026-12-01", "2026-12-02"])
        self.assertEqual(months["2026-11"], {"dates": ["2026-11-26", "2026-11-30"],
                                             "p": {"1111": [90, 95], "2222": [20, 21]}})
        self.assertEqual(months["2026-12"]["p"]["1111"], [100, 120])      # prices.json 為準
        self.assertEqual(index["gaps"], {"1111": [[2, 3]]})               # 興櫃 +60% 不算斷層
        self.assertEqual(index["esbFrom"], "2026-12-01")

    def test_days_outside_window_are_kept(self):
        """prices.json 只留 70 天，興櫃滾出去的日子要靠前次輸出留住。"""
        _, months = build({}, self.HISTORY, self.PRICES, ROWS, [])
        with tempfile.TemporaryDirectory() as tmp:
            for ym, month in months.items():
                (Path(tmp) / f"{ym}.json").write_text(json.dumps(month))
            (Path(tmp) / "index.json").write_text("{}")
            stored = load_stored(Path(tmp))
        later = {"dates": ["2026-12-02", "2026-12-03"], "p": {"3333": [81, 90]}}
        index, months = build(stored, {}, later, ROWS, [])
        self.assertEqual(index["dates"][0], "2026-11-26")
        self.assertEqual(months["2026-12"]["p"]["3333"], [50, 81, 90])


if __name__ == "__main__":
    unittest.main()
