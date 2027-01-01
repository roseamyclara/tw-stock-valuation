"""附註合約負債自動檢查的規則。金額取自真實財報，不連網。"""
import unittest

from build_operating_leads import contract_blank_reason, merge_balance_sheet
from contract_review import needs_account, review


def note(total, current=None, **more):
    row = {"contractTotal": total, "contractTotalSource": "notes", "notesChecked": True, **more}
    return row if current is None else {**row, "contractCurrent": current, "contractCurrentSource": "notes"}


class ContractReview(unittest.TestCase):
    def test_hon_hai_unit_error_is_over_the_account_202603_2317(self):
        wrong = {"2026Q3": note(45_575_808_000_000, 45_575_808_000_000, otherCurrentLiabilities=172_874_416_000)}
        self.assertEqual(review(wrong), ["2026Q3"])
        self.assertIsNone(wrong["2026Q3"]["contractTotal"])
        self.assertEqual(wrong["2026Q3"]["contractHold"]["why"], "over")
        right = {"2026Q3": note(45_575_808_000, 45_575_808_000, otherCurrentLiabilities=172_874_416_000)}
        self.assertEqual(review(right), [])
        self.assertEqual(right["2026Q3"]["contractCurrent"], 45_575_808_000)

    def test_other_periods_from_the_same_report_wait_together(self):
        rows = lambda **old: {
            "2025Q4": {**note(43_885_740_000_000, 43_885_740_000_000), "contractFrom": "202603_2317_AI1.pdf", **old},
            "2026Q3": note(45_575_808_000_000, 45_575_808_000_000, otherCurrentLiabilities=172_874_416_000, notesPdfFilename="202603_2317_AI1.pdf")}
        self.assertEqual(review(rows()), ["2025Q4", "2026Q3"])
        self.assertEqual(review(rows(contractFrom="別份.pdf")), ["2026Q3"])
        self.assertEqual(review(rows(), {"2025Q4": 43_885_740_000_000}), ["2026Q3"])
        twice = rows()
        self.assertEqual((review(twice), review(twice)), (["2025Q4", "2026Q3"],) * 2)

    def test_account_is_asked_for_once(self):
        self.assertTrue(needs_account(note(5)))
        self.assertFalse(needs_account(note(5, otherLiabilities=9)))
        self.assertFalse(needs_account(note(5, otherLiabilitiesChecked=True)))
        self.assertFalse(needs_account({"contractCurrent": 5, "contractCurrentSource": "balance_sheet"}))

    def test_noncurrent_is_compared_with_its_own_account(self):
        row = {"contractNoncurrent": 90, "contractNoncurrentSource": "notes", "otherCurrentLiabilities": 10, "otherNoncurrentLiabilities": 100}
        self.assertEqual(review({"2026Q3": dict(row)}), [])
        self.assertEqual(review({"2026Q3": dict(row, contractNoncurrent=101)}), ["2026Q3"])

    def test_total_without_split_is_compared_with_both_accounts(self):
        limit = dict(otherCurrentLiabilities=60, otherNoncurrentLiabilities=50)
        self.assertEqual(review({"2026Q3": note(100, **limit)}), [])
        self.assertEqual(review({"2026Q3": note(120, **limit)}), ["2026Q3"])
        self.assertEqual(review({"2026Q3": note(120, otherCurrentLiabilities=60)}), [])      # 少一個科目就不比

    def test_financial_statement_without_current_split_uses_other_liabilities(self):
        self.assertEqual(review({"2026Q3": note(4_653_827_849_000, otherLiabilities=30_000_000_000)}), ["2026Q3"])

    def test_big_jump_needs_both_times_and_amount(self):
        hotai = {"2025Q4": note(79_690_000), "2026Q3": note(1_905_000)}                      # 6592：只抓到關係人那一列
        self.assertEqual(review(hotai), ["2026Q3"])
        self.assertEqual(hotai["2026Q3"]["contractHold"]["refPeriod"], "2025Q4")
        self.assertEqual(review({"2025Q4": note(19_000), "2026Q3": note(2_506_000)}), [])    # 金額很小
        self.assertEqual(review({"2025Q4": note(708_144_000), "2026Q3": note(4_047_342_000)}), [])   # 差 6 倍

    def test_confirmed_amount_is_shown_and_only_that_amount(self):
        rows = lambda v: {"2025Q4": note(83_455_000), "2026Q3": note(v)}
        self.assertEqual(review(rows(1_745_435_000), {"2026Q3": 1_745_435_000}), [])
        self.assertEqual(review(rows(1_745_435_001), {"2026Q3": 1_745_435_000}), ["2026Q3"])

    def test_running_twice_gives_the_same_and_confirming_brings_it_back(self):
        rows = {"2025Q4": note(83_455_000), "2026Q3": note(1_745_435_000)}
        self.assertEqual((review(rows), review(rows)), (["2026Q3"], ["2026Q3"]))
        self.assertEqual(contract_blank_reason(rows)["contractHold"]["value"], 1_745_435_000)
        self.assertEqual(review(rows, {"2026Q3": 1_745_435_000}), [])
        self.assertEqual((rows["2026Q3"]["contractTotal"], rows["2026Q3"].get("contractWhy")), (1_745_435_000, None))

    def test_balance_sheet_amounts_are_never_held(self):
        face = lambda v: {"contractCurrent": v, "contractCurrentSource": "balance_sheet", "otherCurrentLiabilities": 1}
        self.assertEqual(review({"2025Q4": face(1_000), "2026Q3": face(900_000_000)}), [])

    def test_amount_listed_later_on_the_balance_sheet_replaces_the_held_one(self):
        rows = {"2025Q4": note(83_455_000, 83_455_000), "2026Q3": note(1_745_435_000, 1_745_435_000)}
        review(rows)
        docs = {"6121": {"periods": rows}}
        merge_balance_sheet(docs, {"6121": {"n": "新普", "i": "電子"}}, "2026Q3",
                            {"6121": {"companyReturned": True, "contractCurrent": 200_000_000, "status": {}}})
        review(rows, {})
        self.assertEqual((rows["2026Q3"]["contractCurrent"], rows["2026Q3"].get("contractTotal")), (200_000_000, None))

    def test_own_line_on_the_balance_sheet_is_not_inside_the_other_account_202602_7966(self):
        row = lambda **more: {"2026Q2": {**note(14_795_000), "contractNoncurrent": 14_795_000, "contractNoncurrentSource": "notes",
                                         "otherCurrentLiabilities": 6_197_000, "otherNoncurrentLiabilities": 1_627_000, **more}}
        self.assertEqual(review(row()), ["2026Q2"])
        self.assertEqual(review(row(contractOnFace=["contractNoncurrent"])), [])

    def test_zero_on_the_balance_sheet_is_not_an_amount_to_compare_with_202603_3042(self):
        zero = {"contractCurrent": 0, "contractCurrentSource": "balance_sheet"}
        rows = {"2025Q4": note(17_579_000, 17_579_000), "2026Q2": dict(zero), "2026Q3": note(21_228_000, 21_228_000)}
        self.assertEqual(review(rows), [])
        rows["2026Q3"] = note(217_228_000, 217_228_000)
        self.assertEqual(review(rows), ["2026Q3"])
        self.assertEqual(rows["2026Q3"]["contractHold"]["refPeriod"], "2025Q4")

    def test_zero_from_the_data_file_does_not_replace_the_note(self):
        docs = {"3042": {"periods": {"2026Q3": note(21_228_000, 21_228_000)}}}
        merge_balance_sheet(docs, {"3042": {"c": "3042", "n": "晶技", "i": "電子零組件業", "m": "listed"}}, "2026Q3",
                            {"3042": {"companyReturned": True, "contractCurrent": 0}})
        self.assertEqual(docs["3042"]["periods"]["2026Q3"]["contractCurrent"], 21_228_000)


if __name__ == "__main__":
    unittest.main()
