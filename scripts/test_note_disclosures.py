from __future__ import annotations

import unittest

from build_note_disclosures import (
    parse_ixbrl_html, parse_pdf_note_text, apply_disclosures,
    empty_note_values, merge_value, apply_history, is_contract_text, parse_report_pages, pdf_amount_multiplier,
    NoReport, NoteClient, plan_jobs, read_one, select_quarter_pdf_filename, UnreadableReport,
)
from build_operating_leads import merge_balance_sheet
from validate_operating import validate_tsmc


class NoteDisclosureParserTests(unittest.TestCase):
    def test_tsmc_style_contract_and_customer_receipts(self):
        html = """<!doctype html>
        <html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
              xmlns:xbrli="http://www.xbrl.org/2003/instance">
        <body>
          <xbrli:context id="I_2026Q2">
            <xbrli:entity><xbrli:identifier scheme="x">2330</xbrli:identifier></xbrli:entity>
            <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
          </xbrli:context>
          <xbrli:context id="I_2025FY">
            <xbrli:entity><xbrli:identifier scheme="x">2330</xbrli:identifier></xbrli:entity>
            <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
          </xbrli:context>

          <p>（二）合約餘額</p>
          <table>
            <tr><th></th><th>115年6月30日</th><th>114年12月31日</th></tr>
            <tr>
              <td>合約負債（帳列應付費用及其他流動負債）</td>
              <td><ix:nonFraction name="tsmc:ContractLiabilities" contextRef="I_2026Q2" scale="3">55,852,048</ix:nonFraction></td>
              <td><ix:nonFraction name="tsmc:ContractLiabilities" contextRef="I_2025FY" scale="3">49,954,384</ix:nonFraction></td>
            </tr>
          </table>

          <p>（三）暫收客戶款</p>
          <table>
            <tr><th></th><th>115年6月30日</th><th>114年12月31日</th></tr>
            <tr>
              <td>流動（帳列應付費用及其他流動負債）</td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsCurrent" contextRef="I_2026Q2" scale="3">141,853,142</ix:nonFraction></td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsCurrent" contextRef="I_2025FY" scale="3">146,559,275</ix:nonFraction></td>
            </tr>
            <tr>
              <td>非流動（帳列其他非流動負債）</td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsNoncurrent" contextRef="I_2026Q2" scale="3">92,372,004</ix:nonFraction></td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsNoncurrent" contextRef="I_2025FY" scale="3">43,298,936</ix:nonFraction></td>
            </tr>
            <tr>
              <td>合計</td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsTotal" contextRef="I_2026Q2" scale="3">234,225,146</ix:nonFraction></td>
              <td><ix:nonFraction name="tsmc:TemporaryReceiptsTotal" contextRef="I_2025FY" scale="3">189,858,211</ix:nonFraction></td>
            </tr>
          </table>
        </body></html>
        """
        result = parse_ixbrl_html(html, "2026Q2")
        self.assertEqual(result["contractCurrent"], 55_852_048_000)
        self.assertEqual(result["customerReceiptsCurrent"], 141_853_142_000)
        self.assertEqual(result["customerReceiptsNoncurrent"], 92_372_004_000)
        self.assertEqual(result["customerReceiptsTotal"], 234_225_146_000)


    def test_regex_fact_extraction_without_html_table_dependency(self):
        # Real MOPS inline-XBRL can be malformed as HTML. Facts must still be
        # extracted directly from ix:nonFraction + xbrli:context.
        html = """<html><body>
        <xbrli:context id="AsOf20260630">
          <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
        </xbrli:context>
        <div>合約負債（帳列應付費用及其他流動負債）
          <ix:nonFraction name="tifrs-notes:ContractLiabilities"
            contextRef="AsOf20260630" scale="3">55,852,048</ix:nonFraction>
        </div>
        <ix:nonFraction name="tifrs-notes:TemporaryReceiptsFromCustomersCurrent"
          contextRef="AsOf20260630" scale="3">141,853,142</ix:nonFraction>
        <ix:nonFraction name="tifrs-notes:TemporaryReceiptsFromCustomersNoncurrent"
          contextRef="AsOf20260630" scale="3">92,372,004</ix:nonFraction>
        <ix:nonFraction name="tifrs-notes:TemporaryReceiptsFromCustomers"
          contextRef="AsOf20260630" scale="3">234,225,146</ix:nonFraction>
        </body></html>"""
        result = parse_ixbrl_html(html, "2026Q2")
        self.assertEqual(result["contractCurrent"], 55_852_048_000)
        self.assertEqual(result["customerReceiptsCurrent"], 141_853_142_000)
        self.assertEqual(result["customerReceiptsNoncurrent"], 92_372_004_000)
        self.assertEqual(result["customerReceiptsTotal"], 234_225_146_000)


    def test_tsmc_style_pdf_note_text(self):
        text = """
        單位：新台幣仟元
        （二）合約餘額
        115年6月30日 114年12月31日 114年6月30日
        合約負債（帳列應付費用及其他流動負債） $ 55,852,048 $ 49,954,384 $ 56,799,375

        （三）暫收客戶款
        115年6月30日 114年12月31日 114年6月30日
        流動（帳列應付費用及其他流動負債） $ 141,853,142 $ 146,559,275 $ 155,973,239
        非流動（帳列其他非流動負債） 92,372,004 43,298,936 65,942,034
        $ 234,225,146 $ 189,858,211 $ 221,915,273
        """
        result = parse_pdf_note_text(text, "2026Q2")
        self.assertEqual(result["contractCurrent"], 55_852_048_000)
        self.assertEqual(result["contractTotal"], 55_852_048_000)
        self.assertEqual(result["customerReceiptsCurrent"], 141_853_142_000)
        self.assertEqual(result["customerReceiptsNoncurrent"], 92_372_004_000)
        self.assertEqual(result["customerReceiptsTotal"], 234_225_146_000)


    def test_wrong_period_is_not_used(self):
        html = """<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
                         xmlns:xbrli="http://www.xbrl.org/2003/instance"><body>
        <xbrli:context id="old"><xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>
        <table><tr><td>合約負債（流動）</td><td>
        <ix:nonFraction name="x:ContractLiabilities" contextRef="old" scale="3">123</ix:nonFraction>
        </td></tr></table>
        </body></html>"""
        result = parse_ixbrl_html(html, "2026Q2")
        self.assertIsNone(result["contractCurrent"])

    def test_pdf_dates_select_requested_column_and_reject_wrong_period(self):
        text = """單位：新台幣仟元
        114年12月31日 115年6月30日 114年6月30日
        合約負債（帳列應付費用及其他流動負債） $ 49,954,384 $ 55,852,048 $ 56,799,375
        """
        self.assertEqual(parse_pdf_note_text(text, "2026Q2")["contractCurrent"], 55_852_048_000)
        self.assertIsNone(parse_pdf_note_text(text, "2026Q1")["contractCurrent"])

    def test_pdf_current_alone_is_not_assumed_total_and_dash_stays_null(self):
        text = """單位：新台幣仟元
        115年6月30日 114年12月31日
        合約負債－流動 $ 0 $ 2,000
        合約負債－非流動 $ - $ 3,000
        """
        parsed = parse_pdf_note_text(text, "2026Q2")
        self.assertEqual(parsed["contractCurrent"], 0)
        self.assertIsNone(parsed["contractNoncurrent"])
        self.assertIsNone(parsed["contractTotal"])

    def test_actual_pdf_wrapped_labels(self):
        from pathlib import Path
        text = Path(__file__).with_name("fixtures").joinpath("tsmc_2026q2_notes.txt").read_text()
        parsed = parse_pdf_note_text(text, "2026Q2")
        row = {}
        apply_disclosures(row, parsed, "C", "mops_pdf_notes")
        validate_tsmc({"periods": {"2026Q2": row}})
        self.assertIsNone(parsed["contractNoncurrent"])
        self.assertEqual(parsed["contractTotal"], 55_852_048_000)

    def test_main_priority_note_refresh_and_failed_refresh_preserves_values(self):
        row = {"contractCurrent": 145_000_000, "contractCurrentSource": "balance_sheet"}
        apply_disclosures(row, {"contractCurrent": 999}, "C")
        self.assertEqual(row["contractCurrent"], 145_000_000)
        self.assertEqual(row["data_source"], "balance_sheet")
        row = {}
        apply_disclosures(row, {"contractCurrent": 100, "customerReceiptsTotal": 300}, "C")
        apply_disclosures(row, {"contractCurrent": 200}, "C", complete=False)
        self.assertEqual(row["contractCurrent"], 200)
        self.assertEqual(row["customerReceiptsTotal"], 300)
        self.assertEqual(row["data_source"], "notes")
        docs = {"2330": {"periods": {"2026Q2": row}}}
        merge_balance_sheet(docs, {"2330": {}}, "2026Q2", {"2330": {
            "companyReturned": True, "contractCurrent": None,
            "inventory": 500, "status": {"contractCurrent": "missing"}}})
        self.assertEqual(row["contractCurrent"], 200)
        self.assertEqual(row["data_source"], "notes")
        self.assertEqual(row["status"]["contractCurrent"], "reported_in_notes")

    def test_conflicts_cannot_be_revived_by_third_fact(self):
        values = empty_note_values()
        for amount in (100, 200, 100):
            merge_value(values, "contractCurrent", amount)
        self.assertIsNone(values["contractCurrent"])

    def test_segment_fact_is_not_company_balance(self):
        html = """<xbrli:context id="segment"><xbrli:entity><xbrli:segment>
        <xbrldi:explicitMember dimension="ProductAxis">ProductA</xbrldi:explicitMember>
        </xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period></xbrli:context>
        <ix:nonFraction name="x:ContractLiabilitiesCurrent" contextRef="segment" scale="3">999</ix:nonFraction>"""
        self.assertIsNone(parse_ixbrl_html(html, "2026Q2")["contractCurrent"])

    def test_default_queue_includes_yoy_and_qoq_periods(self):
        from types import SimpleNamespace
        from build_note_disclosures import period_candidates
        self.assertEqual(period_candidates(SimpleNamespace(years=0), (2026, 2)),
                         ["2025Q2", "2026Q1", "2026Q2"])
        self.assertEqual(period_candidates(SimpleNamespace(years=0), (2027, 1)),
                         ["2026Q1", "2026Q4", "2027Q1"])

    def test_summary_yoy_requires_previous_year(self):
        from build_operating_leads import build_latest
        periods = {"2026Q2": {"contractCurrent": 55_852_048_000}}
        meta = {"2330": {"n": "台積電"}}
        docs = {"2330": {"periods": periods}}
        self.assertIsNone(build_latest(meta, docs)["stocks"]["2330"]["contractCurrentChange"]["yoy"])
        periods["2025Q2"] = {"contractCurrent": 56_799_375_000}
        self.assertEqual(build_latest(meta, docs)["stocks"]["2330"]["contractCurrentChange"]["yoy"], -1.67)

    def test_insurance_contract_liabilities_are_not_customer_contracts(self):
        # IFRS 17：金控的保險合約負債曾被當成合約負債（富邦金 4.65 兆）
        html = """<xbrli:context id="A"><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>
        <table><tr><td>保險合約負債</td><td><ix:nonFraction name="ifrs-full:InsuranceContractLiabilities" contextRef="A" scale="3">4,653,827,849</ix:nonFraction></td></tr>
        <tr><td>再保險合約負債</td><td><ix:nonFraction name="t:ReinsuranceContractLiabilities" contextRef="A" scale="3">99</ix:nonFraction></td></tr></table>"""
        self.assertTrue(all(v is None for v in parse_ixbrl_html(html, "2026Q3").values()))
        self.assertFalse(is_contract_text("保險合約負債 InsuranceContractsLiabilities"))
        # 富邦金 2026Q3 iXBRL 的實際科目與標題
        self.assertFalse(is_contract_text("tifrs-bsci-fh:InsuranceContractAndReinsuranceContractLiabilities"))
        self.assertFalse(is_contract_text("保險合約負債及再保險合約負債"))
        self.assertTrue(is_contract_text("保險合約負債與合約負債"))

    def test_statement_unit_wins_over_millions_in_prose(self):
        self.assertEqual(pdf_amount_multiplier("單位：新台幣仟元 …… 授信額度 500 百萬元"), 1_000)
        self.assertEqual(pdf_amount_multiplier("單位：新台幣百萬元"), 1_000_000)

    def report(self, *notes):
        return ["單位：新台幣仟元\n" + "合併資產負債表會計師" * 400, "授信額度為 500 百萬元", *notes]

    def test_one_report_fills_year_end_and_last_year_only_when_blank(self):
        note = "115年9月30日  114年12月31日  114年9月30日\n合約負債（帳列其他流動負債）  $ 45,575,808  $ 43,885,740  $ 40,546,296"
        parsed = parse_report_pages(self.report(note), "2026Q3")
        self.assertEqual(parsed["contractCurrent"], 45_575_808_000)
        periods = {"2025Q4": {}, "2025Q3": {"contractCurrent": 7, "contractCurrentSource": "balance_sheet"}, "2026Q3": {}}
        self.assertEqual(apply_history(periods, parsed, "202603_2317_AI1.pdf"), ["2025Q4"])
        self.assertEqual(periods["2025Q4"]["contractCurrent"], 43_885_740_000)
        self.assertEqual(periods["2025Q3"]["contractCurrent"], 7)

    def test_missing_report_is_not_a_connection_failure(self):
        # 9103 等存託憑證在官方站沒有電子財報，連續五檔就讓 12/31 那次提早停下
        class Page:
            content = "檔案不存在".encode()
            def raise_for_status(self): pass
        client = NoteClient()
        client.wait = lambda: None
        client.session.get = lambda *a, **k: Page()
        with self.assertRaises(NoReport):
            client.download("9103", "2026Q3")
        client.financial_report_pdf = lambda *a: (_ for _ in ()).throw(UnreadableReport("掃描圖檔"))     # 第一保
        parsed, _, _, complete = read_one(client, "2852", "2026Q3")
        self.assertEqual((parsed.why, complete), ("unreadable", True))
        rows = {"9103": {"periods": {"2026Q3": {"notesStatus": "retry"}}}, "4743": {"periods": {}}}
        meta = {"9103": {"cap": 9, "m": "listed"}, "4743": {"cap": 1, "m": "listed"}}
        self.assertEqual([c for c, _ in plan_jobs(rows, meta, "2026Q3")], ["4743", "9103"])

    def test_holding_company_index_asks_twice(self):     # 金控先出現選公司的頁面
        client, asked = NoteClient(), []
        class Page:
            def __init__(self, text): self.content = text.encode("big5")
        def doc(method, url, **k):
            query = k.get("params") or k.get("data") or {}
            asked.append(query)
            if not query:
                return type("P", (), {"content": b"%PDF-1.4"})()
            if query["step"] == "9":
                return Page('<a href="/pdf/202603_2881_AI1_1.pdf">x</a>')
            return Page("202603_2881_AI1.pdf" if query.get("check2858") else "<input name='check2858' value='Y'>")
        client.doc = doc
        self.assertEqual(client.financial_report_pdf("2881", "2026Q3")[1], "202603_2881_AI1.pdf")
        self.assertEqual([q.get("check2858") for q in asked[:2]], [None, "Y"])

    def test_zero_on_the_balance_sheet_gives_way_to_the_note(self):
        # 晶技：合約負債帳列其他流動負債，官方電子檔寫 0
        note = "115年9月30日  114年12月31日  114年9月30日\n合約負債－流動  $ 21,228  $ 17,579  $ 16,556"
        parsed = parse_report_pages(self.report(note), "2026Q3")
        zero = lambda: {"contractCurrent": 0, "contractCurrentSource": "balance_sheet"}
        periods = {"2025Q4": zero(), "2026Q2": zero(), "2026Q3": zero()}
        self.assertEqual(apply_history(periods, parsed, "202603_3042_AI1.pdf"), ["2025Q4"])
        self.assertEqual((periods["2025Q4"]["contractCurrent"], periods["2025Q4"]["contractCurrentSource"]), (17_579_000, "notes"))
        apply_disclosures(periods["2026Q3"], parsed, "C")
        self.assertEqual(periods["2026Q3"]["contractCurrent"], 21_228_000)
        self.assertEqual(periods["2026Q2"]["contractCurrent"], 0)

    def test_face_lists_only_noncurrent_part(self):
        # 友達：主表只列非流動，流動部分在附註
        note = ("115年9月30日  114年12月31日  114年9月30日\n合約負債－流動  $ 7,190,460  $ 6,071,316  $ 6,596,289\n"
                "合約負債－非流動  2,265,306  2,447,827  1,957,697")
        parsed = parse_report_pages(self.report(note), "2026Q3")
        face = lambda v: {"contractNoncurrent": v, "contractNoncurrentSource": "balance_sheet"}
        periods = {"2025Q3": face(1_957_697_000), "2025Q4": face(1)}
        self.assertEqual(apply_history(periods, parsed, "x.pdf"), ["2025Q3"])
        self.assertEqual((periods["2025Q3"]["contractCurrent"], periods["2025Q3"]["contractTotal"]), (6_596_289_000, 8_553_986_000))
        self.assertEqual(periods["2025Q3"]["contractNoncurrentSource"], "balance_sheet")
        meta = {"2409": {"cap": 1, "m": "listed"}}
        self.assertEqual(plan_jobs({"2409": {"periods": {"2026Q3": face(2_265_306_000)}}}, meta, "2026Q3"), [("2409", "2026Q3")])

    def test_reason_for_blank(self):
        self.assertEqual(parse_report_pages(self.report(), "2026Q3").why, "not_mentioned")
        self.assertEqual(parse_report_pages(self.report("本集團無合約負債。"), "2026Q3").why, "stated_none")
        self.assertEqual(parse_report_pages(self.report("合約負債請詳附註。"), "2026Q3").why, "unreadable")
        with self.assertRaises(UnreadableReport):
            parse_report_pages(["單位：新台幣仟元"], "2026Q3")

    def test_partial_total_never_overrides_balance_sheet(self):
        # 智邦 2026Q3：主表流動 78.98 億，附註的 1.06 億只是其中一部分
        row = {"contractCurrent": 7_897_504_000, "contractCurrentSource": "balance_sheet"}
        apply_disclosures(row, {"contractTotal": 105_982_000}, "C")
        self.assertIsNone(row["contractTotal"])
        docs = {"2345": {"periods": {"2026Q3": {"contractTotal": 105_982_000, "contractTotalSource": "notes"}}}}
        merge_balance_sheet(docs, {"2345": {}}, "2026Q3", {"2345": {
            "companyReturned": True, "contractCurrent": 7_897_504_000, "status": {}}})
        self.assertIsNone(docs["2345"]["periods"]["2026Q3"]["contractTotal"])

    def test_queue_reads_blank_companies_first_then_previous_quarter(self):
        face = {"contractCurrent": 1, "contractCurrentSource": "balance_sheet"}
        note = {"contractCurrent": 1, "contractCurrentSource": "notes", "notesChecked": True, "notesParserVersion": 3}
        nothing = {"contractCurrent": None, "notesChecked": True, "notesParserVersion": 3}
        meta = {"1111": {"cap": 1, "m": "listed"}, "2222": {"cap": 9, "m": "listed"}, "3333": {"cap": 5, "m": "listed"},
                "4444": {"cap": 7, "m": "esb"}, "5555": {"cap": 99, "m": "listed"}, "6666": {"cap": 3, "m": "otc"}}
        docs = {"1111": {"periods": {"2026Q3": {}}}, "2222": {"periods": {"2026Q3": dict(face)}},
                "3333": {"periods": {"2026Q3": dict(note), "2026Q2": {}}}, "4444": {"periods": {"2026Q2": {}}},
                "5555": {"periods": {"2026Q3": dict(nothing)}}, "6666": {"periods": {"2026Q3": {**nothing, "notesParserVersion": 2}}}}
        self.assertEqual(plan_jobs(docs, meta, "2026Q3"),
                         [("4444", "2026Q2"), ("6666", "2026Q3"), ("1111", "2026Q3"), ("3333", "2026Q2"), ("2222", "2026Q3")])
        self.assertNotIn(("2222", "2026Q3"), plan_jobs(docs, meta, "2026Q3", max_listed=0))

    def test_consolidated_report_first_then_standalone(self):
        names = "202603_1234_AI3.pdf 202603_1234_AIA.pdf 202602_1234_AI1.pdf"
        self.assertEqual(select_quarter_pdf_filename(names, "1234", "2026Q3"), "202603_1234_AI3.pdf")
        self.assertEqual(select_quarter_pdf_filename(names + " 202603_1234_AI1.pdf", "1234", "2026Q3"), "202603_1234_AI1.pdf")
        self.assertIsNone(select_quarter_pdf_filename("202603_1234_AIA.pdf", "1234", "2026Q3"))

    def test_latest_says_why_a_company_is_blank(self):
        from build_operating_leads import build_latest
        docs = {"1303": {"periods": {"2026Q3": {"notesChecked": True, "contractWhy": "not_mentioned"}}}, "1304": {"periods": {}}}
        out = build_latest({"1303": {}, "1304": {}}, docs)["stocks"]
        self.assertEqual((out["1303"]["contractWhy"], out["1303"]["contractWhyPeriod"]), ("not_mentioned", "2026Q3"))
        self.assertNotIn("contractWhy", out["1304"])

    def test_latest_shows_noncurrent_only_company(self):
        from build_operating_leads import build_latest
        docs = {"4743": {"periods": {"2026Q3": {"contractNoncurrent": 170_082_000}, "2025Q3": {"contractNoncurrent": 169_248_000}}}}
        out = build_latest({"4743": {}}, docs)["stocks"]["4743"]
        self.assertEqual((out["contractNoncurrentPeriod"], out["contractNoncurrent"]), ("2026Q3", 170_082_000))
        self.assertEqual(out["contractNoncurrentChange"]["yoy"], 0.49)


if __name__ == "__main__":
    unittest.main()
