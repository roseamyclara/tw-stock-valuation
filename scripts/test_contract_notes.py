"""財報附註的合約負債讀法。文字節錄自官方財報 PDF（檔名寫在各測試），欄位間距照原文。"""
import unittest

from contract_notes import about_balance, header_dates, read_contract, tidy, unit_factor, unit_mismatch

K = 1_000


class ContractNotes(unittest.TestCase):
    def day(self, text, date="2026-09-30", factor=K):
        return read_contract([text], factor)["dates"].get(date)

    def test_hon_hai_202603_2317(self):
        text = """
     客戶合約收入                 115年9月30日           114年12月31日           114年9月30日
     預收代購原物料及設備款                    $     31,956,011    $     33,672,402    $     40,737,114
     合約負債                                 45,575,808          43,885,740          40,546,296
     3.合約負債
     本集團因認列客戶合約收入相關之合約負債如下：
                115年9月30日         114年12月31日          114年9月30日          114年1月1日
     合約負債          $   45,575,808    $    43,885,740    $   40,546,296    $    30,060,655
     上述合約負債表列「其他流動負債」項下。
     民國115年及114年7月1日至9月30日暨115年及114年1月1日至9月30日之期初合約
     負債於本期認列收入之金額分別為$2,829,103、$3,028,986、$26,902,682及
"""
        self.assertEqual(self.day(text), {"current": 45_575_808_000, "noncurrent": None, "total": 45_575_808_000})
        self.assertEqual(self.day(text, "2025-09-30")["total"], 40_546_296_000)
        self.assertEqual(self.day(text, "2025-12-31")["total"], 43_885_740_000)

    def test_unit_is_the_statement_unit_not_a_million_mentioned_in_a_note(self):
        pages = ["鴻海精密工業股份有限公司及子公司 單位：新台幣仟元"] * 3 + ["授信額度為新台幣 500 百萬元", "單位：新台幣百萬元"]
        self.assertEqual(unit_factor(pages), 1_000)
        self.assertEqual(unit_factor(["單位：新台幣百萬元"]), 1_000_000)
        with self.assertRaises(ValueError):
            unit_factor(["沒有寫單位"])

    def test_current_and_noncurrent_with_total_and_lookalike_characters_202603_3711(self):
        text = """
                                       115 \uf98e                     114 \uf98e                     114 \uf98e
                                     9 月    30 日            12 月    31 日            9 月    30 日
     合約資產－流動               $   14,499,585           $    7,568,112           $    7,043,593
     合約負債
       帳列其他流動負債            $   9,267,219            $    5,102,734           $    3,535,014
       帳列其他非流動負債              5,368,604                 2,159,283                  94,162
                                  $ 14,635,823             $    7,262,017           $    3,629,176
"""
        self.assertEqual(self.day(text), {"current": 9_267_219_000, "noncurrent": 5_368_604_000, "total": 14_635_823_000})

    def test_section_heading_tells_current_202603_5274(self):
        text = """
     二十、 其他負債
                              115年9月30日       114年12月31日      114年9月30日
     流   動
       其他負債
         退款負債             $    68,925       $    49,363       $    53,295
         合約負債（附註二四）       13,703             5,146             2,390
                              $   115,417       $   110,867       $    92,695
"""
        self.assertEqual(self.day(text)["current"], 13_703_000)

    def test_dotted_dates_202603_2615(self):
        text = """
                                       115.9.30      114.12.31      114.9.30
     合約資產                       $   4,670,860      1,837,024      1,751,541
     合約負債(帳列其他流動負債)       $   4,047,342        708,144        858,162
"""
        self.assertEqual(self.day(text)["current"], 4_047_342_000)
        self.assertEqual(self.day(text, "2025-09-30")["current"], 858_162_000)

    def test_amounts_written_in_a_sentence_202603_6213(self):
        text = """
     合併公司截至民國一一五年九月三十日、一一四年十二月三十一日及九月三十
     日止，來自商品銷貨之合約負債餘額分別為33,081千元、5,207千元及4,464千元(帳
     列其他流動負債)。民國一一五年及一一四年一月一日合約負債期初餘額於民國一
     一五年及一一四年一月一日至九月三十日認列為收入之金額分別為3,817千元及
     4,880千元。合約負債之變動主要係來自滿足履約義務之時點與客戶付款時點之差異。
"""
        self.assertEqual(self.day(text)["current"], 33_081_000)
        self.assertEqual(self.day(text, "2025-12-31")["current"], 5_207_000)

    def test_items_with_total_then_current_split_202603_2646(self):
        text = """
     合約負債
                          115.9.30      114.12.31     114.9.30      114.1.1
     客運服務             $14,108,301   $8,547,408    $8,111,471    $7,709,216
     其他(客戶忠誠度
       計劃等)                955,351      566,393       460,539       218,112
     合   計              $15,063,652   $9,113,801    $8,572,010    $7,927,328
     流   動              $14,372,818   $8,686,147    $8,217,096    $7,737,370
     非   流   動             690,834      427,654       354,914       189,958
"""
        self.assertEqual(self.day(text), {"current": 14_372_818_000, "noncurrent": 690_834_000, "total": 15_063_652_000})
        self.assertEqual(self.day(text, "2024-12-31")["total"], 7_927_328_000)      # 114.1.1 就是 113 年底
        self.assertIsNone(self.day("\n".join(text.split("\n")[:6])))                 # 只看到一部分細項就不採用

    def test_several_contract_rows_are_added_up_202603_1463(self):
        text = """
                              115.9.30      114.12.31     114.9.30
     合約負債-出售不動產      $   193,082      101,108      100,571
     合約負債-工程款              30,027       30,027       30,027
       合   計                $   223,109      131,135      130,598
"""
        self.assertEqual(self.day(text)["total"], 223_109_000)

    def test_single_item_followed_by_another_account_202603_5515(self):
        text = """
                              115年9月30日       114年12月31日
     合約負債
       不動產建造             $    3,146,429     $    2,506,796
     負債準備                 $       98,373     $      114,291
                                   -   25   -
"""
        self.assertEqual(self.day(text)["total"], 3_146_429_000)

    def test_dollar_amounts_in_a_sentence_202603_2108(self):
        text = """(1)本集團於民國 115 年 9 月 30 日、114 年 12 月 31 日及 114 年 9 月 30
     日認列客戶合約收入相關之合約負債金額分別為$84,109、$63,124
     及$62,064。"""
        self.assertEqual(self.day(text)["total"], 84_109_000)

    def test_related_party_table_is_only_a_part_202603_8016(self):
        text = """
     (十二) 合約負債
     關 係 人 類 別      115年9月30日   114年12月31日   114年9月30日
     關聯企業            $       30     $       50      $        9
"""
        self.assertIsNone(self.day(text))

    def test_related_party_items_under_the_label_202603_6592(self):
        got = read_contract(["""4.合約負債(帳列其他流動負債項下)
                                       115年9月30日        114年12月31日         114年9月30日
  －本集團最終母公司                           $           -     $      79,690      $      55,783
  －其他關係人                                       1,905                  -                 -
"""], 1000)
        self.assertEqual(got["dates"], {})

    def test_notes_in_dollars_under_a_thousands_statement_202603_2008(self):
        face = "高興昌鋼鐵股份有限公司 資產負債表 單位:新台幣千元\n流動負債\n負債及權益總計  $  7,724,113\n"
        note = "   115.9.30  114.12.31\n應收票據及帳款  $ 141,333,854  117,443,666\n合約負債－預收貨款  $ {}  277,952\n"
        self.assertTrue(unit_mismatch([face, note.format("2,495,040")]))
        self.assertFalse(unit_mismatch([face, note.format("2,495").replace("141,333,854", "141,334").replace("117,443,666", "117,444")]))

    def test_company_states_it_has_none_202603_2451(self):
        r = read_contract(["2.合約資產及合約負債\n本集團無與客戶合約收入相關之合約資產及合約負債。\n(十九)利息收入"], K)
        self.assertTrue(r["none"])
        self.assertEqual(r["dates"], {})

    def test_insurance_and_changes_are_not_balances(self):
        text = """
                     115年9月30日       114年12月31日
     保險合約負債      4,653,827,849     4,900,000,000
     合約負債增加（減少）   1,385,765        10,113,508
"""
        self.assertEqual(read_contract([text], K)["dates"], {})

    def test_cash_flow_page_is_skipped_and_dash_is_not_zero(self):
        flow = "合 併 現 金 流 量 表\n   115年9月30日   114年9月30日\n   合約負債    1,385,765    10,113,508\n"
        self.assertEqual(read_contract([flow], K)["dates"], {})
        dash = "   115年9月30日   114年12月31日\n   合約負債－流動   $   -    $   2,000\n"
        self.assertIsNone(self.day(dash))
        self.assertEqual(self.day(dash, "2025-12-31")["current"], 2_000_000)

    def test_conflicting_numbers_are_left_blank(self):
        text = "   115年9月30日   114年12月31日\n   合約負債   $   100   $   200\n   合約負債   $   300   $   200\n"
        r = read_contract([text], K)
        self.assertNotIn("2026-09-30", r["dates"])
        self.assertTrue(r["conflicts"])

    def test_period_headers_are_not_balance_dates(self):
        self.assertEqual(header_dates("115年1月1日至9月30日      114年1月1日至9月30日"), ([], 1))
        self.assertEqual(header_dates("115年9月30日  114年12月31日")[0], ["2026-09-30", "2025-12-31"])
        self.assertEqual(tidy("\uf98e"), "年")

    def test_related_party_table_is_only_a_part_202602_6035_and_3473(self):
        whole = "                115.6.30   114.12.31   114.6.30\n 合約負債      171,257     94,580     191,004\n"
        part = ("4.應付關係人款項\n    帳列項目     關係人名稱      115.6.30  114.12.31  114.6.30\n"
                "   應付帳款     臺北市政府     $   802    7,513     316\n                其他         4,395    3,631    3,303\n"
                "                           $  5,197   11,144    3,619\n    合約負債     臺北市政府    $  4,876    2,716     -\n"
                "              國泰世華商業銀行    5,000    2,500    5,000\n")
        got = read_contract([whole, part], K)
        self.assertEqual((got["dates"]["2026-06-30"]["total"], got["conflicts"]), (171_257_000, []))
        chih = ("         合約負債(帳列其他流動負債)   $  7,209   11,702    8,500\n")
        lines = ("3.應收關係人款項、合約資產及合約負債\n     帳列項目      關係人類別/名稱    115.6.30   114.12.31   114.6.30\n"
                 "   應收帳款     互動國際    $   1,302      -      4,007\n   合約資產     互動國際    $   33,019    37,207     -\n"
                 "   合約負債(帳列其    互動國際\n   他流動負債)            $   6,414    10,230     6,414\n")
        got = read_contract(["        115.6.30   114.12.31   114.6.30\n" + chih, lines], K)
        self.assertEqual(got["dates"]["2025-12-31"], {"current": 11_702_000, "noncurrent": None, "total": 11_702_000})
        self.assertEqual(got["conflicts"], [])

    def test_only_a_total_row_under_the_sentence_202603_6243(self):
        text = """
     (2) 合約餘額
          本公司認列客戶合約收入相關之合約負債（帳列其他流動負債科目項下）如下:
                          115.09.30          114.12.31         114.09.30         114.01.01
          合        計                 $21                 $-             $430                  $-
"""
        self.assertEqual(self.day(text), {"current": 21_000, "noncurrent": None, "total": 21_000})
        self.assertEqual(self.day(text, "2025-09-30")["total"], 430_000)

    def test_line_on_the_balance_sheet_itself_202602_7978(self):
        text = """
          合  併  資  產  負  債  表
                      115 年 6 月 30 日     114 年 12 月 31 日 114 年 6 月 30 日
      負債及權益       附註     金     額    %   金          額    %   金          額    %
2130     合約負債－流動              六(十六)              27,315     -        15,736    -         17,737    -
2150     應付票據                 七(二)                    -     -           472    -             89    -
"""
        got = read_contract([text], K)
        self.assertEqual([got["dates"][d]["current"] for d in ("2026-06-30", "2025-12-31", "2025-06-30")], [27_315_000, 15_736_000, 17_737_000])
        self.assertEqual(got["face"]["2026-06-30"], ["current"])

    def test_only_noncurrent_is_the_whole_202602_7966(self):
        text = """
     (二) 合約餘額
                      115年6月30日  114年12月31日  114年6月30日  114年1月1日
     應收帳款（含關係人）   $ 113,914  $ 111,534  $ 108,520  $  94,681
     合約負債－非流動     $  14,795  $  -  $  -  $  -
"""
        self.assertEqual(self.day(text, "2026-06-30"), {"current": None, "noncurrent": 14_795_000, "total": 14_795_000})
        self.assertIsNone(self.day(text + "合約負債－流動請詳附註。", "2026-06-30")["total"])

    def test_sentence_after_company_name(self):      # 202603_3325
        page = """115年9月30日 114年12月31日
        應收帳款 $ 5,000 $ 6,000
        合併公司於 115 年 9 月 30 日暨 114 年 12 月 31 日及 9 月 30 日
        來自商品銷貨之合約負債（帳列其他流動負債）餘額分別為 5,236
        仟元、6,540 仟元及 6,222 仟元。合約負債之變動主要係來自滿足履
        約義務之時點與客戶付款時點之差異。"""
        got = read_contract([page], K)["dates"]
        self.assertEqual({d: v["total"] for d, v in got.items()},
                         {"2026-09-30": 5236000, "2025-12-31": 6540000, "2025-09-30": 6222000})

    def test_zero_in_words_and_opening_balance_sentence(self):
        self.assertTrue(read_contract(["1.本集團認列客戶合約收入相關之合約負債為$0。"], K)["none"])       # 202602_6999
        self.assertFalse(read_contract(["本集團認列之合約負債為$0.5億。"], K)["none"])
        self.assertFalse(about_balance("民國一一四年一月一日合約負債期初餘額於民國一一四年一月一日至六月三十"))   # 202602_6979

    def test_disposed_subsidiary_is_not_a_balance_202603_2449(self):
        self.assertFalse(about_balance("負  債\n合約負債  (19,810)\n應付帳款  (862,448)"))
        self.assertTrue(about_balance("合約負債(帳列其他流動負債)如附表"))


if __name__ == "__main__":
    unittest.main()
