import csv
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import detect_trade  # noqa: E402


def _make_fake_hwpx(path, paragraphs):
    xml_body = "".join(f"<hp:p><hp:run><hp:t>{p}</hp:t></hp:run></hp:p>" for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">{xml_body}</hs:sec>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Contents/section0.xml", xml.encode("utf-8"))


def _make_fake_docx(path, paragraphs):
    xml_body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{xml_body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))


def _make_fake_hwp5(path, paragraphs):
    """최소 규격의 실제 OLE2 + 압축된 HWP 5.0(BodyText/Section0) 바이너리 생성."""
    # 1) HWP FileHeader (compressed flag = 1 at offset 36)
    file_header = bytearray(256)
    file_header[:17] = b"HWP Document File"
    struct.pack_into("<I", file_header, 36, 1)  # compressed = True

    # 2) HWP Section0 payload: HWPTAG_PARA_TEXT (tag_id=67) records
    sec_raw = bytearray()
    for p in paragraphs:
        encoded = (p + "\r").encode("utf-16le")
        hdr = (67 & 0x3FF) | (0 << 10) | ((len(encoded) & 0xFFF) << 20)
        sec_raw.extend(struct.pack("<I", hdr))
        sec_raw.extend(encoded)
    comp_obj = zlib.compressobj(level=6, wbits=-15)
    sec_compressed = comp_obj.compress(bytes(sec_raw)) + comp_obj.flush()

    # 스트림 크기를 mini_cutoff(4096) 이상으로 패딩해 일반 FAT 체인으로 저장
    sec_size = len(sec_compressed)
    fh_size = len(file_header)
    sec_padded = sec_compressed.ljust(4096, b"\x00")
    fh_padded = bytes(file_header).ljust(4096, b"\x00")

    # Sector layout (512B sectors):
    # 0: FAT, 1: Directory (4 entries = 512B), 2..9: FileHeader (8 sectors), 10..17: Section0 (8 sectors)
    sec_size_unit = 512
    END = 0xFFFFFFFE
    FREE = 0xFFFFFFFF
    FATSECT = 0xFFFFFFFD

    fat = [FREE] * 128
    fat[0] = FATSECT
    fat[1] = END
    for i in range(2, 9):
        fat[i] = i + 1
    fat[9] = END
    for i in range(10, 17):
        fat[i] = i + 1
    fat[17] = END

    def dir_entry(name, obj_type, left, right, child, start, size):
        e = bytearray(128)
        nb = (name + "\x00").encode("utf-16le")
        e[:len(nb)] = nb
        struct.pack_into("<H", e, 64, len(nb))
        e[66] = obj_type
        e[67] = 1  # black
        struct.pack_into("<3I", e, 68, left, right, child)
        struct.pack_into("<I", e, 116, start)
        struct.pack_into("<I", e, 120, size)
        return bytes(e)

    # Dir tree: 0=Root -> child 1(FileHeader), right 2(BodyText) -> child 3(Section0)
    dirs = (
        dir_entry("Root Entry", 5, FREE, FREE, 1, END, 0)
        + dir_entry("FileHeader", 2, FREE, 2, FREE, 2, fh_size)
        + dir_entry("BodyText", 1, FREE, FREE, 3, 0, 0)
        + dir_entry("Section0", 2, FREE, FREE, FREE, 10, sec_size)
    )

    header = bytearray(512)
    header[:8] = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
    struct.pack_into("<H", header, 24, 0x003E)
    struct.pack_into("<H", header, 26, 0x0003)
    struct.pack_into("<H", header, 28, 0xFFFE)
    struct.pack_into("<H", header, 30, 9)   # 512B sector
    struct.pack_into("<H", header, 32, 6)   # 64B mini sector
    struct.pack_into("<I", header, 44, 1)   # num FAT sectors
    struct.pack_into("<I", header, 48, 1)   # first dir sector
    struct.pack_into("<I", header, 56, 4096)  # mini cutoff
    struct.pack_into("<I", header, 60, END)  # first minifat
    struct.pack_into("<I", header, 64, 0)    # num minifat
    struct.pack_into("<I", header, 68, END)  # first difat
    struct.pack_into("<I", header, 72, 0)    # num difat
    difat = [0] + [FREE] * 108
    struct.pack_into("<109I", header, 76, *difat)

    fat_bytes = struct.pack("<128I", *fat)
    raw = bytes(header) + fat_bytes + dirs + fh_padded + sec_padded
    Path(path).write_bytes(raw)


class TestDetectTrade(unittest.TestCase):
    def test_all_23_rules_match_raw_csv_subcategories_exactly(self):
        """detect_trade.TRADE_RULES의 23개 표준 중분류가 실제 raw/*.csv와 100% 일치하는지 검증."""
        csv_subs = set()
        for p in sorted((ROOT / "raw").glob("*.csv")):
            with open(p, encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    csv_subs.add((r["대분류"], r["중분류"]))
        rule_subs = {(r["cat"], r["sub"]) for r in detect_trade.TRADE_RULES}
        self.assertEqual(len(rule_subs), 23)
        self.assertEqual(rule_subs, csv_subs)

    def test_no_false_overlap_and_law_name_and_exclude_filtering(self):
        # 1) 토목건축공사업은 건축공사업/토목공사업으로 중복 매칭되면 안 됨
        res = detect_trade.detect_trades(notice_texts=["업종제한: 토목건축공사업(0003)"])
        self.assertEqual(res["recommendedSubs"], ["토목건축공사업"])
        self.assertEqual(res["confidence"], "high")

        # 2) 법률명('전기공사업법')만 있고 실제 면허는 정보통신공사업인 경우 오탐 방지
        res2 = detect_trade.detect_trades(notice_texts=["전기공사업법 제1조와 달리 「정보통신공사업법」에 따른 정보통신공사업을 등록한 자"])
        self.assertEqual(res2["recommendedSubs"], ["정보통신공사업"])

        # 3) '(토목공사업 제외)' 괄호 안 제외 문구는 마스킹되어 매칭되지 않음
        res3 = detect_trade.detect_trades(notice_texts=["입찰참가자격: 건축공사업 등록업체 (토목공사업 제외)"])
        self.assertEqual(res3["recommendedSubs"], ["건축공사업"])

        # 4) 구 전문건설 업종명(토공사업·포장공사업, 가스시설시공업) → 표준 중분류 매핑
        res4 = detect_trade.detect_trades(notice_texts=["입찰참가자격: 토공사업 또는 가스시설시공업(제1종) 등록업체"])
        self.assertEqual(res4["recommendedSubs"], ["지반조성·포장", "기계설비·가스공사업"])

        # 5) 한컴 HWP 유니코드 가운뎃점(U+22C5 '⋅' 등) 정규화 및 나라장터 공식 업종코드(0001/0002/0003/4989)
        res5 = detect_trade.detect_trades(notice_texts=["입찰참가자격: 기계설비\u22c5가스공사업 등록업체"])
        self.assertEqual(res5["recommendedSubs"], ["기계설비·가스공사업"])
        res6 = detect_trade.detect_trades(notice_texts=["업종코드: 0001, 업종코드: 0002, 업종코드: 0003"])
        self.assertEqual(res6["recommendedSubs"], ["토목공사업", "건축공사업", "토목건축공사업"])
        res7 = detect_trade.detect_trades(notice_texts=["업종코드: 4989"])
        self.assertEqual(res7["recommendedSubs"], ["지반조성·포장"])

    def test_qualification_section_priority_ignores_irrelevant_mentions(self):
        long_doc = (
            "입찰공고 제2026-100호\n"
            "1. 공사개요\n" + ("본 공사는 일반 건축물 개보수 사업입니다. " * 25) + "\n"
            "2. 입찰참가자격\n"
            "「건설산업기본법」에 의한 실내건축공사업을 등록한 업체로서 주된 영업소가 서울특별시에 소재한 자.\n"
            "3. 기타사항\n"
            "향후 별도 발주 예정인 전기공사업 및 소방시설공사업과 공정 협조가 필요합니다.\n"
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "notice.txt"
            f.write_text(long_doc, encoding="cp949")
            res = detect_trade.detect_trades(attachments=[f])
            self.assertEqual(res["recommendedSubs"], ["실내건축"])
            self.assertEqual(res["trades"][0]["sourceType"], "attachment_qualification")
            self.assertEqual(res["trades"][0]["confidence"], "high")

    def test_hwpx_docx_hwp_attachment_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)

            hwpx = td_path / "공고문.hwpx"
            _make_fake_hwpx(hwpx, ["입찰공고", "2. 입찰참가자격", "전문소방시설공사업을 등록한 업체"])
            r_hwpx = detect_trade.detect_trades(attachments=[hwpx])
            self.assertEqual(r_hwpx["recommendedSubs"], ["소방시설공사업(전문)"])
            self.assertEqual(r_hwpx["trades"][0]["file"], "공고문.hwpx")

            docx = td_path / "공고문.docx"
            _make_fake_docx(docx, ["입찰공고", "입찰참가자격: 철근·콘크리트공사업 등록자"])
            r_docx = detect_trade.detect_trades(attachments=[docx])
            self.assertEqual(r_docx["recommendedSubs"], ["철근·콘크리트"])

            hwp = td_path / "공고문.hwp"
            _make_fake_hwp5(hwp, ["입찰공고 제2026-5호", "입찰참가자격: 기계설비\u22c5가스공사업 및 전기공사업을 모두 보유한 자"])
            r_hwp = detect_trade.detect_trades(attachments=[hwp])
            self.assertEqual(r_hwp["recommendedSubs"], ["기계설비·가스공사업", "전기공사업"])

    def test_priority_order_and_title_fallback(self):
        # 1순위(상세공고)가 있으면 2순위(붙임파일)보다 우선
        with tempfile.TemporaryDirectory() as td:
            att = Path(td) / "a.txt"
            att.write_text("전기공사업 등록업체", encoding="utf-8")
            res = detect_trade.detect_trades(
                notice_texts=["업종제한: 토목공사업(0001)"],
                attachments=[att],
                title="전기설비 공사",
            )
            self.assertEqual(res["recommendedSubs"], ["토목공사업"])
            self.assertEqual(res["trades"][0]["sourceType"], "notice_detail")

        # 3순위(공고명 추정) — low 신뢰도 + 경고 포함
        res_title = detect_trade.detect_trades(title="남양주진접2 A-1BL 아파트 가스시설공사")
        self.assertEqual(res_title["recommendedSubs"], ["기계설비·가스공사업"])
        self.assertEqual(res_title["confidence"], "low")
        self.assertTrue(any("추정" in w for w in res_title["warnings"]))

    def test_bid_json_notice_license_and_attachment_objects(self):
        with tempfile.TemporaryDirectory() as td:
            att = Path(td) / "notice.hwp"
            _make_fake_hwp5(att, [
                "입찰공고 제2026-7709호",
                "1. 공사개요",
                "본 공사는 고속국도 건설공사 제1공구 본선 및 부대시설 시공을 대상으로 하는 대형 토목공사입니다. " * 12,
                "4. 입찰참가자격",
                "4.1 건설산업기본법에 의한 토목공사업 또는 토목건축공사업을 등록한 업체이어야 합니다.",
            ])

            # 1) notice.licenseText가 있으면 1순위로 판별
            bid_with_lic = {
                "title": "테스트 공사",
                "notice": {
                    "ok": True,
                    "licenseText": "요구면허: 기계설비·가스공사업",
                    "attachments": [{"path": str(att), "name": att.name}],
                },
            }
            r1 = detect_trade.detect_trades(bid_json=bid_with_lic)
            self.assertEqual(r1["recommendedSubs"], ["기계설비·가스공사업"])
            self.assertEqual(r1["trades"][0]["sourceType"], "notice_detail")

            # 2) notice.licenseText가 없으면 notice.attachments[].path로 2순위 판별
            bid_attach_only = {
                "title": "테스트 고속국도 공사",
                "notice": {
                    "ok": True,
                    "licenseText": None,
                    "attachments": [{"path": str(att), "name": att.name}],
                },
            }
            r2 = detect_trade.detect_trades(bid_json=bid_attach_only)
            self.assertEqual(r2["recommendedSubs"], ["토목공사업", "토목건축공사업"])
            self.assertEqual(r2["trades"][0]["sourceType"], "attachment_qualification")

    def test_check_capability_auto_sub_integration(self):
        sample_records = [
            {"cat": "종합건설", "sub": "토목건축공사업", "rank": 1, "name": "삼성물산 주식회사", "rep": "오세철", "addr": "서울", "reg": "668", "amt": 34878471},
            {"cat": "소방설비", "sub": "소방시설공사업(전문)", "rank": 1, "name": "삼성물산 주식회사", "rep": "오세철", "addr": "서울", "reg": "2016-02-00340", "amt": 263009},
        ]
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            data_file = td_path / "norm.json"
            data_file.write_text(json.dumps(sample_records, ensure_ascii=False), encoding="utf-8")
            hwpx = td_path / "notice.hwpx"
            _make_fake_hwpx(hwpx, ["입찰공고", "입찰참가자격: 전문소방시설공사업 등록업체"])
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_capability.py"),
                 "--amount-m", "200000", "--company", "삼성물산",
                 "--attachment", str(hwpx), "--data", str(data_file), "--format", "json"],
                capture_output=True, text=True, check=True,
            )
            out = json.loads(proc.stdout)
            self.assertEqual(out["meta"]["subs"], ["소방시설공사업(전문)"])
            self.assertEqual(out["companies"][0]["count"], 1)
            self.assertEqual(out["companies"][0]["rows"][0]["sub"], "소방시설공사업(전문)")
            self.assertTrue(out["companies"][0]["rows"][0]["standalone"]["pass"])


if __name__ == "__main__":
    unittest.main()
