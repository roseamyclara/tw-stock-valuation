"""大盤指數：解析、壓縮與還原。python -m unittest test_taiex"""
import json
import unittest
from datetime import date

import kline as K
import taiex as T


class Taiex(unittest.TestCase):
    P = json.dumps({"stat": "OK", "fields": ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"],
                    "data": [["115/12/23", "1", "2", "3", "25,900.10"], ["115/12/24", "1", "2", "3", "26,000.55"]]})

    def test_parse(self):
        self.assertEqual(T.parse(self.P, "p", date(2026, 12, 1)), {"2026-12-23": 25900.10, "2026-12-24": 26000.55})
        t = json.dumps({"stat": "OK", "fields": ["日　期", "發行量加權股價報酬指數"], "data": [["115/12/24", "59,035.59"]]})
        self.assertEqual(T.parse(t, "t", date(2026, 12, 1)), {"2026-12-24": 59035.59})
        with self.assertRaises(K.Unexpected):      # 忽略月份、回別的月
            T.parse(self.P, "p", date(2026, 11, 1))
        with self.assertRaises(K.Unexpected):      # 欄位改了
            T.parse(t, "p", date(2026, 12, 1))
        self.assertEqual(T.parse('{"stat":"很抱歉，沒有符合條件的資料!"}', "p", date(2027, 1, 1)), {})

    def test_pack(self):
        days = {"2026-12-24": [26000.55, 59035.59], "2026-12-23": [25900.1, 58800.0], "2026-12-25": [1.0, None]}
        doc = T.pack(days)
        self.assertEqual(doc["asOf"], "2026-12-24")
        self.assertEqual(T.unpack(doc), {"2026-12-23": [25900.1, 58800.0], "2026-12-24": [26000.55, 59035.59]})
        self.assertEqual(T.unpack(None), {})


if __name__ == "__main__":
    unittest.main()
