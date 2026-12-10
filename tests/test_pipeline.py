import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_html
import check_capability
import normalize


class TestNormalize(unittest.TestCase):
    def test_parse_and_cleaners(self):
        self.assertEqual(normalize.parse_number(" 1,234,567 "), 1234567.0)
        self.assertIsNone(normalize.parse_number("N/A"))
        self.assertEqual(normalize.clean_reg(" 668.0 "), "668")
        self.assertEqual(normalize.clean_reg("경기-00093"), "경기-00093")
        self.assertEqual(normalize.clean_bizno("123-45-67890"), "1234567890")

    def test_recompute_ranks_competition_ties(self):
        recs = [
            {"sub": "토목", "name": "C건설", "amt": 100, "rank": 99},
            {"sub": "토목", "name": "A건설", "amt": 300, "rank": 99},
            {"sub": "토목", "name": "B건설", "amt": 300, "rank": 99},
            {"sub": "토목", "name": "D건설", "amt": 50, "rank": 99},
        ]
        normalize.recompute_ranks(recs)
        by_name = {r["name"]: r["rank"] for r in recs}
        self.assertEqual(by_name["A건설"], 1)
        self.assertEqual(by_name["B건설"], 1)
        self.assertEqual(by_name["C건설"], 3)
        self.assertEqual(by_name["D건설"], 4)

    def test_q4_upper_bound_and_negative_and_q5_q6_strict(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            csv_path = td_path / "test.csv"
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["대분류", "중분류", "순위", "상호", "대표자", "소재지", "등록번호", "시공능력평가액", "사업자번호"])
                # 의도적 오류: 전기설비 상한(50조=50,000,000백만원) 초과, 1위 rank != 1, 음수 1건, 잘못된 사업자번호
                w.writerow(["전기설비", "전기공사업", "2", "초과전기", "홍길동", "서울", "서울-1", "99999999", "12345"])
                w.writerow(["전기설비", "전기공사업", "1", "음수전기", "김철수", "서울", "서울-2", "-10", "1234567890"])
            src = {"file": "test.csv", "cat": "전기설비", "divisor": 1, "rank_policy": "source", "baseline_rows": 2}
            errors, warnings = [], []
            normalize.load_source(src, errors, warnings, raw_dir=td_path)
            joined = "\n".join(errors)
            self.assertIn("[Q4]", joined)
            self.assertIn("음수 평가액", joined)
            self.assertIn("[Q5]", joined)
            self.assertIn("[Q6]", joined)

    def test_pack_and_extract_from_html_roundtrip(self):
        sample = [
            {"cat": "종합건설", "sub": "토목건축공사업", "rank": 1, "name": "삼성물산", "rep": "오세철", "addr": "서울", "reg": "668", "amt": 34878471},
            {"cat": "전기설비", "sub": "전기공사업", "rank": 1, "name": "테스트전기", "rep": "김대표", "addr": "경기", "reg": "경기-1", "amt": 1500000},
        ]
        packed = build_html.pack_records(sample)
        with tempfile.TemporaryDirectory() as td:
            html_file = Path(td) / "out.html"
            html_file.write_text(
                f"<script>\nconst DATA = {json.dumps(packed, ensure_ascii=False, separators=(',', ':'))};\n</script>",
                encoding="utf-8",
            )
            warnings = []
            extracted = normalize.extract_from_html(html_file, {"전기설비"}, warnings)
            self.assertEqual(len(extracted), 1)
            self.assertEqual(extracted[0]["name"], "테스트전기")
            self.assertEqual(extracted[0]["amt"], 1500000)


class TestCheckCapability(unittest.TestCase):
    def setUp(self):
        self.sample_records = [
            {"cat": "종합건설", "sub": "토목건축공사업", "rank": 1, "name": "삼성물산 주식회사", "rep": "오세철", "addr": "서울", "reg": "668", "amt": 34878471},
            {"cat": "종합건설", "sub": "토목건축공사업", "rank": 2, "name": "현대건설(주)", "rep": "이한우", "addr": "서울", "reg": "24", "amt": 18271436},
            {"cat": "전문건설", "sub": "실내건축", "rank": 10, "name": "(주)한성건설", "rep": "김갑동", "addr": "서울", "reg": "서울-1", "amt": 5000},
            {"cat": "전문건설", "sub": "실내건축", "rank": 20, "name": "한성건설(주)", "rep": "이을동", "addr": "부산", "reg": "부산-2", "amt": 3000},
        ]

    def test_normalize_company_name(self):
        self.assertEqual(check_capability.normalize_company_name("현대건설(주)"), "현대건설")
        self.assertEqual(check_capability.normalize_company_name("현대건설 주식회사"), "현대건설")
        self.assertEqual(check_capability.normalize_company_name("㈜ 현대 건설"), "현대건설")

    def test_parse_company_spec(self):
        self.assertEqual(check_capability.parse_company_spec("삼성물산:60"), ("삼성물산", 60.0))
        self.assertEqual(check_capability.parse_company_spec("현대건설:40%"), ("현대건설", 40.0))
        self.assertEqual(check_capability.parse_company_spec("대우건설"), ("대우건설", None))

    def test_evaluate_standalone_and_share(self):
        # 기준금액 20조원(=20,000,000백만원), 현대건설(18,271,436백만원) 지분 40%(=8,000,000백만원)
        ev = check_capability.evaluate_company(
            self.sample_records, "현대건설 주식회사", basis_won=20_000_000_000_000, share_pct=40, subs=["토목건축"]
        )
        self.assertEqual(ev["matchType"], "exact")
        self.assertEqual(ev["count"], 1)
        row = ev["rows"][0]
        self.assertFalse(row["standalone"]["pass"])   # 단독 미달
        self.assertTrue(row["shareEval"]["pass"])     # 지분 충족

    def test_multi_entity_warning(self):
        ev = check_capability.evaluate_company(self.sample_records, "한성건설", basis_won=4_000_000_000)
        self.assertTrue(ev["multiEntityWarning"])
        self.assertEqual(ev["distinctEntityCount"], 2)

    def test_cli_with_bid_json(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            data_file = td_path / "norm.json"
            data_file.write_text(json.dumps(self.sample_records, ensure_ascii=False), encoding="utf-8")
            bid_file = td_path / "result.json"
            bid_file.write_text(json.dumps({
                "ok": True,
                "siteName": "한국도로공사 전자조달",
                "bidNo": "202607709",
                "title": "테스트 고속국도 공사",
                "winner": "현대건설 주식회사",
                "basis": {"label": "예정가격", "amount": 10_000_000_000_000},
            }, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_capability.py"),
                 "--bid-json", str(bid_file), "--data", str(data_file), "--format", "json"],
                capture_output=True, text=True, check=True,
            )
            out = json.loads(proc.stdout)
            self.assertEqual(out["meta"]["basisLabel"], "예정가격")
            self.assertEqual(out["summary"]["contractType"], "standalone")
            self.assertTrue(any("대표사/낙찰자 1곳" in w for w in out["summary"]["warnings"]))
            self.assertEqual(out["companies"][0]["count"], 1)
            self.assertTrue(out["companies"][0]["rows"][0]["standalone"]["pass"])

    def test_jv_and_standalone_summary(self):
        # 2개사 공동수급 (지분 60% + 40% = 100%, 기준금액 20조원)
        c1 = check_capability.evaluate_company(self.sample_records, "삼성물산", 20_000_000_000_000, share_pct=60, subs=["토목건축"])
        c2 = check_capability.evaluate_company(self.sample_records, "현대건설", 20_000_000_000_000, share_pct=40, subs=["토목건축"])
        s = check_capability.summarize_contract([c1, c2], 20_000_000_000_000)
        self.assertEqual(s["contractType"], "jv")
        self.assertEqual(s["warnings"], [])
        self.assertEqual(s["bySub"][0]["standalonePass"], 1)
        self.assertEqual(s["bySub"][0]["standaloneFail"], 1)
        self.assertEqual(s["bySub"][0]["sharePass"], 2)
        self.assertEqual(s["bySub"][0]["combinedReference"]["totalAmtMillion"], 34878471 + 18271436)
        self.assertTrue(s["bySub"][0]["combinedReference"]["pass"])

        # 지분율 합계 != 100% 경고 검증
        c2_bad = check_capability.evaluate_company(self.sample_records, "현대건설", 20_000_000_000_000, share_pct=30, subs=["토목건축"])
        s_bad = check_capability.summarize_contract([c1, c2_bad], 20_000_000_000_000)
        self.assertTrue(any("90%" in w for w in s_bad["warnings"]))

        # 단독이행
        c_only = check_capability.evaluate_company(self.sample_records, "삼성물산", 20_000_000_000_000, subs=["토목건축"])
        s_only = check_capability.summarize_contract([c_only], 20_000_000_000_000)
        self.assertEqual(s_only["contractType"], "standalone")


class TestDatasetMapSync(unittest.TestCase):
    def test_dataset_map_matches_raw_files(self):
        dm = json.loads((ROOT / "dataset-map.json").read_text(encoding="utf-8"))
        self.assertEqual(dm["year"], 2026)
        self.assertIn("Construction_data_new", dm["index_url"])
        for entry in dm["files"]:
            p = ROOT / "raw" / entry["file_name"]
            self.assertTrue(p.exists(), f"missing {p}")
            with open(p, encoding="utf-8-sig", newline="") as f:
                row_cnt = sum(1 for _ in csv.DictReader(f))
            self.assertEqual(row_cnt, entry["rows"], f"row count mismatch for {entry['file_name']}")


if __name__ == "__main__":
    unittest.main()
