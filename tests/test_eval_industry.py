"""detect_eval_industry.py 단위 테스트 — 공고문 문구(2026-12 실제 공고에서 발췌)로 평가기준 업종 추출 확인."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import detect_eval_industry as ev  # noqa: E402

# 나라장터 종합심사낙찰제 입찰공고설명서 (PDF 추출이라 띄어쓰기가 빠진 형태 그대로)
G2B = """
 1.7. 추정금액 : 217,768,531,000원【(추정가격) 194,289,071,000원+(부가가치세)
 5,977,141,000원 + (도급자설치관급금액) 17,502,319,000원】
 1.8.업종별추정금액및업종별금액(추정가격+부가가치세)
업종 추정금액(비율) 추정가격+부가가치세(비율)
건축공사업 197,182,502,000원(90.5%) 180,207,826,000원(90.0%)
토목공사업 20,586,029,000원(9.5%) 20,058,386,000원(10.0%)
 1.9.공사구분:종합공사
 2.2. 종합심사낙찰제 적용대상 공사이며,심사대상주업종은건축공사업입니다.
 3.4. 단독수급체 또는 공동수급체의 시공능력평가액이 해당공사의 추정가격에
미달될 경우 입찰에 참가할 수 없습니다.
3.1 평가대상 업종은 건축공사업이며 건축공사(토목건축공사업자의 경우 건축
부문)의 시공능력공시액을 기준으로 시공비율을 산정합니다.
"""

# LH 적격심사 입찰공고문 (HWP)
LH = """
 나. 입찰공고일 기준으로 관련 협회에 의하여 확정된 가장 최근년도 기계설비⋅가스공사업[주력분야 가스시설공사(제1종)] 시공능력 평가액이 본 공사 추정가격(1,152,053,000원) 이상인 업체
  1) 본 건의 적격심사 대상업종은 기계설비⋅가스공사업[주력분야 가스시설공사(제1종)] 입니다.
"""

# 한국도로공사 통합 입찰공고문 (HWP, 공구별 ①②③번 건)
EX = """
* 시공자격 업종별 추정금액
  ①번건 : 종합공사업 : 토목공사업 또는 토목건축공사업 ￦262,238,990,000-
  ②번건 : 종합공사업 : 토목공사업 또는 토목건축공사업 ￦268,166,578,000-
* 공사현장
  ①번건 : 세종특별자치시 연서면 기룡리
    4.1.1 공동수급체의 대표자는 입찰공고일 기준 토목공사업(토목건축공사업 업체는 토목분야) 시공능력평가액이 [①번 건] 2,057억원 이상이면 됩니다.
    2.1 당해공사의 ‘업종’은 토목이며, ‘동일공종그룹’은 교통시설입니다.
"""


class EvalIndustryTest(unittest.TestCase):
    def test_g2b_target_industry_and_division(self):
        r = ev.analyze_text(G2B)
        self.assertEqual(r["industry"], "건축공사업")
        self.assertEqual(r["standardSubs"], ["건축공사업"])
        self.assertEqual(r["division"], "건축부문")
        self.assertEqual(r["lookupSubs"], ["건축공사업", "토목건축공사업"])  # 토건 업체도 조회되도록
        self.assertTrue(r["notes"])
        self.assertTrue(any("심사대상주업종" in s for s in r["targetIndustry"]))
        self.assertIn("건축공사업 197,182,502,000원(90.5%) 180,207,826,000원(90.0%)", r["industryAmounts"])
        self.assertTrue(any("추정가격에" in s for s in r["capabilityRule"]))
        self.assertTrue(r["amountLines"] and "도급자설치관급금액" in r["amountLines"][0])

    def test_lh_qualification_industry(self):
        r = ev.analyze_text(LH)
        self.assertTrue(r["industry"].startswith("기계설비⋅가스공사업"))
        self.assertEqual(r["standardSubs"], ["기계설비·가스공사업"])
        self.assertIsNone(r["division"])
        self.assertEqual(r["lookupSubs"], ["기계설비·가스공사업"])
        self.assertEqual(r["notes"], [])
        self.assertTrue(any("추정가격(1,152,053,000원) 이상" in s for s in r["capabilityRule"]))

    def test_ex_quoted_industry_and_amount_lines_stop_at_next_heading(self):
        r = ev.analyze_text(EX)
        self.assertEqual(r["industry"], "토목")
        self.assertEqual(r["standardSubs"], ["토목공사업"])
        self.assertEqual(r["division"], "토목분야")
        self.assertEqual(len(r["industryAmounts"]), 2)  # '* 공사현장' 앞에서 멈춤
        self.assertTrue(all("토목건축공사업" in s for s in r["industryAmounts"]))

    def test_no_match(self):
        r = ev.analyze_text("본 공사는 청렴계약제가 적용됩니다.")
        self.assertIsNone(r["industry"])
        self.assertEqual(r["standardSubs"], [])
        self.assertEqual(r["targetIndustry"], [])


if __name__ == "__main__":
    unittest.main()
