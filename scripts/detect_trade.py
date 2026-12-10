#!/usr/bin/env python3
"""입찰공고 상세·붙임파일(PDF/HWPX/HWP/DOCX/TXT)·개찰결과에서 시공능력 표준 공종(23개 중분류) 자동 판별.

판별 우선순위 (보증서 검토 오판 방지):
  1순위 (high, 상세공고 확정): 입찰공고 상세의 업종제한·면허제한·참가자격 텍스트 (--notice-text / --notice-file / bid-json.notice)
  2순위 (high/medium, 공고문 확정/추정): 공고 붙임파일의 [입찰참가자격] 조항 및 본문 (--attachment)
  3순위 (low, 공고명 추정): 개찰결과 공고명·구분 키워드 (--bid-json / --title) — 추정 후보만 제시

사용법:
    python3 scripts/detect_trade.py --notice-text "업종제한: 토목건축공사업(0003)"
    python3 scripts/detect_trade.py --attachment 입찰공고문.hwpx --attachment 과업지시서.pdf
    python3 scripts/detect_trade.py --bid-json data/bid_result/.../result.json --attachment 공고문.hwp
    python3 scripts/detect_trade.py --title "남양주진접2 A-1BL 아파트 가스시설공사" --format json
"""
import argparse
import html
import json
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

# 23개 표준 공종(중분류) 정의 — raw/*.csv 중분류 명칭과 1:1 일치해야 함.
# 순서가 중요: 복합/구체 업종(토목건축공사업, 실내건축공사업, 전문/일반소방, 조경식재·시설물 등)을
# 상위·단순 업종(토목공사업, 건축공사업, 조경공사업 등)보다 먼저 검사해 span 소비로 부분중복을 차단한다.
TRADE_RULES = [
    # --- 1) 종합건설 (복합 업종 우선) ---
    {
        "cat": "종합건설",
        "sub": "토목건축공사업",
        "formal": [
            r"토목\s*[·ㆍ\-\/]?\s*건축\s*공사업(?!법)",
            r"토건\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0003\b",
        ],
        "title_hints": [
            r"아파트\s*건설\s*공사",
            r"공동주택\s*건설\s*공사",
            r"주상복합\s*건설\s*공사",
            r"토목\s*[·ㆍ\/]?\s*건축\s*공사",
        ],
    },
    {
        "cat": "종합건설",
        "sub": "산업환경설비공사업",
        "formal": [
            r"산업\s*[·ㆍ\-\/]?\s*환경\s*설비\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0004\b",
        ],
        "title_hints": [
            r"산업\s*환경\s*설비\s*공사",
            r"소각\s*시설.*설치\s*공사",
            r"하수\s*처리장.*설비\s*공사",
            r"플랜트.*설비\s*공사",
        ],
    },
    # --- 2) 전문건설 (이름에 '건축', '조경', '토목' 등이 포함된 구체 업종을 종합건설보다 먼저 스캔) ---
    {
        "cat": "전문건설",
        "sub": "실내건축",
        "formal": [
            r"실내\s*건축\s*공사업(?!법)",
            r"실내\s*건축\s*업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0006\b",
        ],
        "title_hints": [
            r"실내\s*건축\s*공사",
            r"인테리어\s*공사",
            r"내부\s*인테리어",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "조경식재·시설물",
        "formal": [
            r"조경\s*식재\s*[·ㆍ\-\/]?\s*시설물\s*(?:설치\s*)?공사업(?!법)",
            r"조경\s*식재\s*공사업(?!법)",
            r"조경\s*시설물\s*(?:설치\s*)?공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0024|0025)\b",
        ],
        "title_hints": [
            r"조경\s*식재\s*공사",
            r"조경\s*시설물\s*(?:설치\s*)?공사",
            r"수목\s*식재\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "지반조성·포장",
        "formal": [
            r"지반\s*조성\s*[·ㆍ\-\/]?\s*포장\s*공사업(?!법)",
            r"지반\s*조성\s*공사업(?!법)",
            r"토공\s*사업(?!법)",
            r"포장\s*공사업(?!법)",
            r"보링\s*[·ㆍ\-\/]?\s*그라우팅(?:\s*[·ㆍ\-\/]?\s*파일)?\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0007|0020|0022|4989)\b",
        ],
        "title_hints": [
            r"아스콘\s*포장\s*공사",
            r"도로\s*포장\s*(?:보수\s*)?공사",
            r"포장\s*공사",
            r"토공사",
            r"지반\s*조성",
            r"보링\s*[·ㆍ\/]?\s*그라우팅",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "금속·창호·지붕·건축물조립",
        "formal": [
            r"금속\s*[·ㆍ\-\/]?\s*창호\s*[·ㆍ\-\/]?\s*지붕\s*[·ㆍ\-\/]?\s*건축물\s*조립\s*공사업(?!법)",
            r"금속\s*구조물\s*[·ㆍ\-\/]?\s*창호(?:\s*[·ㆍ\-\/]?\s*온실)?\s*공사업(?!법)",
            r"지붕\s*[·ㆍ\-\/]?\s*판금\s*[·ㆍ\-\/]?\s*건축물\s*조립\s*공사업(?!법)",
            r"지붕\s*[·ㆍ\-\/]?\s*건축물\s*조립\s*공사업(?!법)",
            r"금속\s*창호\s*공사업(?!법)",
            r"창호\s*공사업(?!법)",
        ],
        "title_hints": [
            r"창호\s*(?:교체|설치)?\s*공사",
            r"금속\s*공사",
            r"지붕\s*(?:개량|교체|방수)?\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "도장·습식·방수·석공",
        "formal": [
            r"도장\s*[·ㆍ\-\/]?\s*습식\s*[·ㆍ\-\/]?\s*방수\s*[·ㆍ\-\/]?\s*석공\s*(?:사업|공사업)(?!법)",
            r"습식\s*[·ㆍ\-\/]?\s*방수\s*공사업(?!법)",
            r"미장\s*[·ㆍ\-\/]?\s*방수\s*[·ㆍ\-\/]?\s*조적\s*공사업(?!법)",
            r"도장\s*공사업(?!법)",
            r"방수\s*공사업(?!법)",
            r"석공\s*사업(?!법)",
            r"석\s*공사업(?!법)",
        ],
        "title_hints": [
            r"(?:외벽|내부|재)?도장\s*공사",
            r"(?:옥상|지하)?방수\s*공사",
            r"석공사",
            r"미장\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "철근·콘크리트",
        "formal": [
            r"철근\s*[·ㆍ\-\/]?\s*콘크리트\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0014\b",
        ],
        "title_hints": [
            r"철근\s*[·ㆍ\/]?\s*콘크리트\s*공사",
            r"골조\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "구조물해체·비계",
        "formal": [
            r"구조물\s*해체\s*[·ㆍ\-\/]?\s*비계\s*공사업(?!법)",
            r"비계\s*[·ㆍ\-\/]?\s*구조물\s*해체\s*공사업(?!법)",
            r"구조물\s*해체\s*공사업(?!법)",
            r"비계\s*공사업(?!법)",
        ],
        "title_hints": [
            r"(?:건축물|구조물)?\s*(?:철거|해체)\s*공사",
            r"비계\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "상·하수도",
        "formal": [
            r"상\s*[·ㆍ\-\/]?\s*하수도\s*(?:설비\s*)?공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0019\b",
        ],
        "title_hints": [
            r"상\s*[·ㆍ\/]?\s*하수도\s*(?:정비|관로|설비)?\s*공사",
            r"(?:상수|하수)\s*관로\s*(?:정비|신설|교체)?\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "철도·궤도",
        "formal": [
            r"철도\s*[·ㆍ\-\/]?\s*궤도\s*공사업(?!법)",
            r"궤도\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0021\b",
        ],
        "title_hints": [
            r"궤도\s*(?:부설|정비|개량)?\s*공사",
            r"철도\s*궤도\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "철강구조물",
        "formal": [
            r"철강\s*구조물\s*공사업(?!법)",
            r"강\s*구조물\s*공사업(?!법)",
            r"철강재\s*설치\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0027|0028)\b",
        ],
        "title_hints": [
            r"철강\s*구조물\s*공사",
            r"강\s*구조물\s*(?:제작|설치)?\s*공사",
            r"철골\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "수중·준설",
        "formal": [
            r"수중\s*[·ㆍ\-\/]?\s*준설\s*공사업(?!법)",
            r"수중\s*공사업(?!법)",
            r"준설\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0023|0030)\b",
        ],
        "title_hints": [
            r"준설\s*공사",
            r"수중\s*공사",
        ],
    },
    {
        "cat": "전문건설",
        "sub": "승강기·삭도",
        "formal": [
            r"승강기\s*[·ㆍ\-\/]?\s*삭도\s*공사업(?!법)",
            r"승강기\s*설치\s*공사업(?!법)",
            r"삭도\s*설치\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0029|0031)\b",
        ],
        "title_hints": [
            r"(?:승강기|엘리베이터)\s*(?:설치|교체)\s*공사",
            r"삭도\s*공사",
        ],
    },
    # --- 3) 소방설비 (전문/일반(기계)/일반(전기) 구체 표기 우선) ---
    {
        "cat": "소방설비",
        "sub": "소방시설공사업(전문)",
        "formal": [
            r"전문\s*소방\s*시설\s*공사업(?!법)",
            r"소방\s*시설\s*공사업\s*[\(（]\s*전문\s*[\)）]",
            r"업종\s*코드\s*[:：]?\s*0041\b",
        ],
        "title_hints": [
            r"소방\s*(?:시설)?\s*공사",
            r"스프링클러\s*(?:설치|교체)?\s*공사",
            r"자동화재탐지",
        ],
    },
    {
        "cat": "소방설비",
        "sub": "소방시설공사업(일반·기계)",
        "formal": [
            r"일반\s*소방\s*시설\s*공사업\s*[\(（]?\s*기계(?:\s*분야)?\s*[\)）]?",
            r"소방\s*시설\s*공사업\s*[\(（]\s*일반\s*[·ㆍ\-\/]?\s*기계\s*[\)）]",
            r"업종\s*코드\s*[:：]?\s*0042\b",
        ],
        "title_hints": [],
    },
    {
        "cat": "소방설비",
        "sub": "소방시설공사업(일반·전기)",
        "formal": [
            r"일반\s*소방\s*시설\s*공사업\s*[\(（]?\s*전기(?:\s*분야)?\s*[\)）]?",
            r"소방\s*시설\s*공사업\s*[\(（]\s*일반\s*[·ㆍ\-\/]?\s*전기\s*[\)）]",
            r"업종\s*코드\s*[:：]?\s*0043\b",
        ],
        "title_hints": [],
    },
    # --- 4) 기계설비·가스 / 전기 / 정보통신 ---
    {
        "cat": "기계설비",
        "sub": "기계설비·가스공사업",
        "formal": [
            r"기계\s*설비\s*[·ㆍ\-\/]?\s*가스\s*공사업(?!법)",
            r"기계\s*설비\s*공사업(?!법)",
            r"가스\s*시설\s*시공업(?:\s*\(?제?[123]종\)?)?(?!법)",
            r"가스\s*난방\s*공사업(?!법)",
            r"난방\s*시공업(?:\s*\(?제?[123]종\)?)?(?!법)",
            r"업종\s*코드\s*[:：]?\s*(?:0017|0026|0062)\b",
        ],
        "title_hints": [
            r"가스\s*시설\s*공사",
            r"기계\s*설비\s*공사",
            r"(?:냉난방|공조|배관|보일러)\s*(?:설비\s*)?(?:설치|교체)?\s*공사",
        ],
    },
    {
        "cat": "전기설비",
        "sub": "전기공사업",
        "formal": [
            r"전기\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0037\b",
        ],
        "title_hints": [
            r"전기\s*(?:설비)?\s*공사",
            r"수변전\s*(?:설비)?\s*공사",
            r"(?:가로등|보안등|조명)\s*(?:설치|교체)?\s*공사",
            r"태양광\s*(?:발전\s*설비)?\s*(?:설치)?\s*공사",
        ],
    },
    {
        "cat": "정보통신",
        "sub": "정보통신공사업",
        "formal": [
            r"정보\s*통신\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0036\b",
        ],
        "title_hints": [
            r"정보\s*통신\s*(?:설비)?\s*공사",
            r"통신\s*(?:선로|설비)?\s*공사",
            r"CCTV\s*(?:설치|교체)?\s*공사",
            r"광케이블\s*(?:포설)?\s*공사",
        ],
    },
    # --- 5) 종합건설 단일 업종 (구체 전문건설/복합 업종을 먼저 소비한 뒤 스캔) ---
    {
        "cat": "종합건설",
        "sub": "토목공사업",
        "formal": [
            r"토목\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0001\b",
        ],
        "title_hints": [
            r"고속국도.*건설\s*공사",
            r"(?:국도|지방도|도로)\s*(?:확포장|건설|개설)\s*공사",
            r"(?:교량|터널|하천|제방|항만)\s*(?:건설|정비|복구|신설)?\s*공사",
            r"토목\s*공사",
        ],
    },
    {
        "cat": "종합건설",
        "sub": "건축공사업",
        "formal": [
            r"건축\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0002\b",
        ],
        "title_hints": [
            r"(?:청사|학교|도서관|체육관|병원|공장|물류센터)\s*(?:신축|증축|개축|리모델링)\s*공사",
            r"(?:신축|증축|리모델링)\s*공사",
            r"건축\s*공사",
        ],
    },
    {
        "cat": "종합건설",
        "sub": "조경공사업",
        "formal": [
            r"조경\s*공사업(?!법)",
            r"업종\s*코드\s*[:：]?\s*0005\b",
        ],
        "title_hints": [
            r"조경\s*공사",
            r"공원\s*조성\s*공사",
        ],
    },
]

# 일반 '소방시설공사업'(전문/일반 구분 누락 시 fallback 패턴)
GENERIC_FIRE_RE = re.compile(r"소방\s*시설\s*공사업(?!법)")

# 입찰공고문에서 자격 조항 섹션을 발라내기 위한 제목 패턴
QUAL_HEADING_RE = re.compile(
    r"(?:^|\n)\s*(?:[0-9]{1,2}\s*[.\)]|[가-하]\s*[.\)]|[①-⑮]|[■●◆▪▶□\-*]|제\s*\d+\s*조)?\s*"
    r"(?:입찰\s*참가\s*자격|참가\s*자격|업종\s*제한|면허\s*제한|적용\s*업종|입찰\s*자격|등록\s*업종|공사\s*업종)"
)
NEXT_MAJOR_HEADING_RE = re.compile(
    r"(?:\n)\s*(?:[0-9]{1,2}\s*\.|[■●◆▪]|제\s*\d+\s*조)\s*"
    r"(?:현장\s*설명|입찰\s*보증금|입찰서\s*제출|입찰\s*일정|개찰|낙찰자\s*결정|예정\s*가격|청렴|기타\s*사항|입찰의\s*무효|하도급|공동\s*계약|공동\s*도급)"
)

# 괄호 안의 제외 문구(예: "(토목공사업 제외)")는 스캔 전 마스킹해 오탐 방지
PAREN_EXCLUDE_RE = re.compile(r"[\(（][^\)）]{0,60}(?:제외|해당\s*없음|불가)[^\)）]{0,20}[\)）]")


# ---------------------------------------------------------------------------
# 첨부파일 텍스트 추출기 (PDF / HWPX / HWP / DOCX / TXT / HTML)
# ---------------------------------------------------------------------------

def _read_text_auto_encoding(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _extract_pdf(path):
    warnings = []
    text = None
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception:
        if shutil.which("pdftotext"):
            proc = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True, text=True, check=False,
            )
            if proc.returncode == 0:
                text = proc.stdout
    if text is None:
        warnings.append(f"{path.name}: PDF 텍스트 추출 불가 (pypdf 또는 pdftotext 필요)")
        return "", warnings
    if len(text.strip()) < 20:
        warnings.append(f"{path.name}: PDF 텍스트가 거의 없음 (스캔 이미지 PDF 가능성 — 직접 확인 필요)")
    return text, warnings


def _extract_hwpx(path):
    """HWPX(OWPML ZIP)에서 Contents/section*.xml 텍스트 추출."""
    chunks = []
    with zipfile.ZipFile(path) as zf:
        sections = sorted(
            n for n in zf.namelist()
            if re.fullmatch(r"Contents/section\d+\.xml", n, re.IGNORECASE)
        )
        for sec in sections:
            root = ET.fromstring(zf.read(sec))
            # 문단(<hp:p>) 단위로 줄바꿈 유지
            for elem in root.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "t" and elem.text:
                    chunks.append(elem.text)
                elif tag == "p":
                    chunks.append("\n")
    return "".join(chunks), []


def _extract_docx(path):
    """DOCX(OOXML ZIP)에서 word/document.xml 텍스트 추출."""
    chunks = []
    with zipfile.ZipFile(path) as zf:
        if "word/document.xml" not in zf.namelist():
            return "", [f"{path.name}: word/document.xml 없음"]
        root = ET.fromstring(zf.read("word/document.xml"))
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "t" and elem.text:
                chunks.append(elem.text)
            elif tag in ("p", "tr"):
                chunks.append("\n")
            elif tag == "tc":
                chunks.append(" ")
    return "".join(chunks), []


class _MiniOleReader:
    """외부 의존성 없이 구형 HWP(OLE2 Compound File) 스트림을 읽는 경량 파서."""

    MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
    END_OF_CHAIN = 0xFFFFFFFE
    FREE_SECT = 0xFFFFFFFF

    def __init__(self, data):
        if len(data) < 512 or data[:8] != self.MAGIC:
            raise ValueError("OLE2 형식이 아님")
        self.data = data
        self.sec_size = 1 << struct.unpack_from("<H", data, 30)[0]
        self.mini_sec_size = 1 << struct.unpack_from("<H", data, 32)[0]
        self.first_dir = struct.unpack_from("<I", data, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        self.first_minifat = struct.unpack_from("<I", data, 60)[0]
        self.num_minifat = struct.unpack_from("<I", data, 64)[0]
        self.first_difat = struct.unpack_from("<I", data, 68)[0]
        self.num_difat = struct.unpack_from("<I", data, 72)[0]

        self.fat = self._load_fat()
        self.entries = self._load_dirs()
        self.streams = {}
        self._walk_dir(0, "")
        root = self.entries[0] if self.entries else None
        self.mini_stream = self._read_chain(root["start"], root["size"]) if root and root["size"] > 0 else b""
        self.minifat = self._load_minifat()

    def _sector_bytes(self, sid):
        off = 512 + sid * self.sec_size
        return self.data[off: off + self.sec_size]

    def _load_fat(self):
        fat_sectors = [
            s for s in struct.unpack_from("<109I", self.data, 76)
            if s not in (self.FREE_SECT, self.END_OF_CHAIN)
        ]
        difat_sec = self.first_difat
        per_sec = self.sec_size // 4
        for _ in range(self.num_difat):
            if difat_sec in (self.FREE_SECT, self.END_OF_CHAIN):
                break
            vals = struct.unpack_from(f"<{per_sec}I", self._sector_bytes(difat_sec), 0)
            for s in vals[:-1]:
                if s not in (self.FREE_SECT, self.END_OF_CHAIN):
                    fat_sectors.append(s)
            difat_sec = vals[-1]
        fat = []
        for fs in fat_sectors:
            sec = self._sector_bytes(fs)
            if len(sec) == self.sec_size:
                fat.extend(struct.unpack_from(f"<{per_sec}I", sec, 0))
        return fat

    def _read_chain(self, start, size=None):
        out = bytearray()
        cur = start
        seen = set()
        while cur not in (self.END_OF_CHAIN, self.FREE_SECT) and cur < len(self.fat) and cur not in seen:
            seen.add(cur)
            out.extend(self._sector_bytes(cur))
            if size is not None and len(out) >= size:
                return bytes(out[:size])
            cur = self.fat[cur]
        return bytes(out[:size] if size is not None else out)

    def _load_minifat(self):
        if self.first_minifat in (self.END_OF_CHAIN, self.FREE_SECT) or self.num_minifat == 0:
            return []
        raw = self._read_chain(self.first_minifat)
        return list(struct.unpack_from(f"<{len(raw) // 4}I", raw, 0))

    def _load_dirs(self):
        raw = self._read_chain(self.first_dir)
        entries = []
        for off in range(0, len(raw) - 127, 128):
            name_len = struct.unpack_from("<H", raw, off + 64)[0]
            name = raw[off: off + max(0, min(64, name_len - 2))].decode("utf-16le", errors="ignore")
            obj_type = raw[off + 66]
            left_sib, right_sib, child_id = struct.unpack_from("<3I", raw, off + 68)
            start = struct.unpack_from("<I", raw, off + 116)[0]
            size = struct.unpack_from("<I", raw, off + 120)[0]
            entries.append({
                "name": name, "type": obj_type, "left": left_sib, "right": right_sib,
                "child": child_id, "start": start, "size": size,
            })
        return entries

    def _walk_dir(self, idx, prefix, visited=None):
        if visited is None:
            visited = set()
        if idx >= len(self.entries) or idx in visited or idx == self.FREE_SECT:
            return
        visited.add(idx)
        e = self.entries[idx]
        if e["type"] == 5:  # Root Entry
            self._walk_dir(e["child"], "", visited)
            return
        self._walk_dir(e["left"], prefix, visited)
        cur_path = f"{prefix}/{e['name']}" if prefix else e["name"]
        if e["type"] == 2:
            self.streams[cur_path] = e
        elif e["type"] == 1:
            self._walk_dir(e["child"], cur_path, visited)
        self._walk_dir(e["right"], prefix, visited)

    def read_stream(self, name):
        e = self.streams.get(name)
        if not e:
            return None
        if e["size"] == 0:
            return b""
        if e["size"] < self.mini_cutoff and self.mini_stream and self.minifat:
            out = bytearray()
            cur = e["start"]
            seen = set()
            while cur not in (self.END_OF_CHAIN, self.FREE_SECT) and cur < len(self.minifat) and cur not in seen:
                seen.add(cur)
                off = cur * self.mini_sec_size
                out.extend(self.mini_stream[off: off + self.mini_sec_size])
                if len(out) >= e["size"]:
                    return bytes(out[:e["size"]])
                cur = self.minifat[cur]
            return bytes(out[:e["size"]])
        return self._read_chain(e["start"], e["size"])


def _decode_hwp_para_text(payload):
    """HWP HWPTAG_PARA_TEXT(67) 레코드 페이로드 → 문자열."""
    # HWP 5.0 확장 제어문자(16바이트 = UTF-16LE 8 code units)
    extended_ctrl = {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}
    chars = []
    i = 0
    n = len(payload) - 1
    while i < n:
        code = struct.unpack_from("<H", payload, i)[0]
        if code in extended_ctrl:
            i += 16
            continue
        if code in (10, 13):
            chars.append("\n")
        elif code == 9:
            chars.append("\t")
        elif code in (24, 30, 31):
            chars.append(" ")
        elif code >= 32:
            chars.append(chr(code))
        i += 2
    return "".join(chars)


def _extract_hwp_section_text(section_bytes, compressed=True):
    data = zlib.decompress(section_bytes, -15) if compressed else section_bytes
    lines = []
    pos = 0
    total = len(data)
    while pos + 4 <= total:
        hdr = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        tag_id = hdr & 0x3FF
        size = (hdr >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > total:
                break
            size = struct.unpack_from("<I", data, pos)[0]
            pos += 4
        if pos + size > total:
            break
        if tag_id == 67:  # HWPTAG_PARA_TEXT
            txt = _decode_hwp_para_text(data[pos: pos + size]).strip()
            if txt:
                lines.append(txt)
        pos += size
    return "\n".join(lines)


def _extract_hwp(path):
    """구형 HWP(5.0 OLE2) 본문 추출 — BodyText/Section* 우선, 실패 시 PrvText 사용."""
    warnings = []
    try:
        ole = _MiniOleReader(Path(path).read_bytes())
    except Exception as e:
        return "", [f"{path.name}: HWP 파일 파싱 실패 ({e})"]

    fh = ole.read_stream("FileHeader")
    compressed = True
    encrypted = False
    if fh and len(fh) >= 40:
        flags = struct.unpack_from("<I", fh, 36)[0]
        compressed = bool(flags & 1)
        encrypted = bool(flags & 2)
    if encrypted:
        return "", [f"{path.name}: 암호화된 HWP 파일이라 본문을 읽을 수 없습니다"]

    sec_names = sorted(
        n for n in ole.streams
        if re.fullmatch(r"BodyText/Section\d+", n)
    )
    texts = []
    for sn in sec_names:
        raw = ole.read_stream(sn)
        if not raw:
            continue
        try:
            texts.append(_extract_hwp_section_text(raw, compressed=compressed))
        except Exception:
            continue

    body = "\n".join(t for t in texts if t).strip()
    if body:
        return body, warnings

    prv = ole.read_stream("PrvText")
    if prv:
        prv_text = prv.decode("utf-16le", errors="ignore").strip()
        if prv_text:
            warnings.append(f"{path.name}: BodyText 추출 실패로 미리보기(PrvText) 텍스트만 사용")
            return prv_text, warnings

    return "", [f"{path.name}: HWP 본문 텍스트를 추출하지 못했습니다"]


def extract_file_text(path):
    """파일 확장자에 따라 텍스트를 추출하고 (text, warnings) 반환."""
    p = Path(path)
    if not p.exists():
        return "", [f"파일이 존재하지 않습니다: {p}"]
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _extract_pdf(p)
    if ext == ".hwpx":
        return _extract_hwpx(p)
    if ext == ".hwp":
        return _extract_hwp(p)
    if ext == ".docx":
        return _extract_docx(p)
    if ext in (".html", ".htm"):
        raw = _read_text_auto_encoding(p)
        cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        return html.unescape(cleaned), []
    if ext in (".txt", ".md", ".csv", ".json"):
        return _read_text_auto_encoding(p), []
    return "", [f"{p.name}: 지원하지 않는 첨부 형식({ext}) — PDF/HWPX/HWP/DOCX/TXT/HTML 지원"]


# ---------------------------------------------------------------------------
# 공종 매칭 엔진
# ---------------------------------------------------------------------------

def extract_qualification_sections(text):
    """공고문에서 '입찰참가자격 / 업종제한' 조항 구간만 우선 발췌한다."""
    if not text or len(text) < 400:
        return ""
    sections = []
    for m in QUAL_HEADING_RE.finditer(text):
        start = m.start()
        tail = text[m.end(): m.end() + 2500]
        next_m = NEXT_MAJOR_HEADING_RE.search(tail)
        end = m.end() + (next_m.start() if next_m else min(len(tail), 1800))
        snippet = text[start:end].strip()
        if snippet:
            sections.append(snippet)
    return "\n\n".join(sections)


def _extract_evidence(text, start, end, radius=55):
    """매칭 위치 주변 문맥을 한 줄 근거 문장으로 정제."""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    snippet = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if lo > 0:
        snippet = "…" + snippet
    if hi < len(text):
        snippet = snippet + "…"
    return snippet


def _spans_overlap(span, used_spans):
    s1, e1 = span
    return any(s1 < e2 and s2 < e1 for s2, e2 in used_spans)


MIDDLE_DOT_TRANS = str.maketrans({
    "\u22c5": "·",  # ⋅ DOT OPERATOR (한컴 HWP 기본 가운뎃점)
    "\u2024": "·",  # ․ ONE DOT LEADER
    "\u318d": "·",  # ㆍ HANGUL LETTER ARAEA
    "\uff65": "·",  # ･ HALFWIDTH KATAKANA MIDDLE DOT
    "\u2219": "·",  # ∙ BULLET OPERATOR
    "\u2022": "·",  # • BULLET
    "\u30fb": "·",  # ・ KATAKANA MIDDLE DOT
})


def scan_text_for_trades(text, mode="formal"):
    """텍스트에서 23개 표준 공종 패턴을 스캔한다.
    mode='formal': 정식 법정 업종명·구 업종명·업종코드 스캔
    mode='title':  공고명 키워드 추정 스캔
    """
    if not text or not text.strip():
        return [], []
    # 한컴 HWP의 다양한 가운뎃점 유니코드(⋅, ․, ㆍ 등)를 표준 '·'로 1:1 치환 (인덱스 유지)
    normalized = text.translate(MIDDLE_DOT_TRANS)
    # '(...제외)' 괄호 안 텍스트를 동일 길이 공백으로 마스킹해 오탐 차단 (인덱스 유지)
    masked = PAREN_EXCLUDE_RE.sub(lambda m: " " * len(m.group(0)), normalized)

    used_spans = []
    found = {}
    extra_warnings = []

    key = "formal" if mode == "formal" else "title_hints"
    for rule in TRADE_RULES:
        for pat in rule[key]:
            for m in re.finditer(pat, masked, flags=re.IGNORECASE):
                span = (m.start(), m.end())
                if _spans_overlap(span, used_spans):
                    continue
                used_spans.append(span)
                sub = rule["sub"]
                if sub not in found:
                    found[sub] = {
                        "cat": rule["cat"],
                        "sub": sub,
                        "matchedKeyword": m.group(0).strip(),
                        "evidence": _extract_evidence(text, m.start(), m.end()),
                        "pos": m.start(),
                    }

    # formal 모드에서 '전문/일반' 구분 없는 단순 '소방시설공사업' 처리
    if mode == "formal":
        for m in GENERIC_FIRE_RE.finditer(masked):
            span = (m.start(), m.end())
            if _spans_overlap(span, used_spans):
                continue
            used_spans.append(span)
            sub = "소방시설공사업(전문)"
            if sub not in found:
                found[sub] = {
                    "cat": "소방설비",
                    "sub": sub,
                    "matchedKeyword": m.group(0).strip(),
                    "evidence": _extract_evidence(text, m.start(), m.end()),
                    "pos": m.start(),
                }
                extra_warnings.append(
                    "공고문에 '소방시설공사업'의 전문/일반(기계·전기) 구분이 명시되지 않아 '소방시설공사업(전문)'을 우선 제안했습니다. 일반소방 해당 여부를 확인하세요."
                )

    ordered = sorted(found.values(), key=lambda x: x["pos"])
    for item in ordered:
        item.pop("pos", None)
    return ordered, extra_warnings


def detect_trades(notice_texts=None, attachments=None, bid_json=None, title=None):
    """3단계 우선순위로 표준 공종(23개 중분류)을 판별하고 구조화된 결과를 반환한다."""
    notice_texts = list(notice_texts or [])
    attachments = [Path(p) for p in (attachments or [])]
    warnings = []
    extracted_files = []

    bid_title = title
    bid_category = None
    if bid_json:
        if not bid_title and bid_json.get("title"):
            bid_title = bid_json["title"]
        if bid_json.get("category"):
            bid_category = bid_json["category"]
        # fetch_bid_result.js가 수집한 입찰공고 상세·붙임파일 자동 활용
        notice_obj = bid_json.get("notice") or {}
        if isinstance(notice_obj, dict):
            for k in ("licenseText", "licenseLimit", "tradeText", "text"):
                if notice_obj.get(k):
                    notice_texts.append(str(notice_obj[k]))
            for ap in notice_obj.get("attachments") or []:
                ap_path = ap.get("path") if isinstance(ap, dict) else ap
                if not ap_path:
                    continue
                p = Path(ap_path)
                if p.exists() and p not in attachments:
                    attachments.append(p)

    # 1순위: 입찰공고 상세 화면의 업종제한·참가자격 텍스트
    for idx, ntxt in enumerate(notice_texts):
        if not ntxt or not ntxt.strip():
            continue
        qual = extract_qualification_sections(ntxt)
        matches, w = scan_text_for_trades(qual or ntxt, mode="formal")
        if not matches and qual:
            matches, w = scan_text_for_trades(ntxt, mode="formal")
        warnings.extend(w)
        if matches:
            for m in matches:
                m.update({
                    "confidence": "high",
                    "sourceType": "notice_detail",
                    "sourceLabel": "상세공고 확정",
                    "file": None,
                })
            return _build_result(matches, warnings, extracted_files)

    # 2순위: 공고 붙임파일 (PDF / HWPX / HWP / DOCX / TXT)
    attach_matches = []
    seen_subs = set()
    for path in attachments:
        txt, fw = extract_file_text(path)
        warnings.extend(fw)
        extracted_files.append({"file": str(path), "name": path.name, "chars": len(txt)})
        if not txt.strip():
            continue
        qual = extract_qualification_sections(txt)
        if qual:
            matches, w = scan_text_for_trades(qual, mode="formal")
            warnings.extend(w)
            if matches:
                for m in matches:
                    if m["sub"] not in seen_subs:
                        seen_subs.add(m["sub"])
                        m.update({
                            "confidence": "high",
                            "sourceType": "attachment_qualification",
                            "sourceLabel": "공고문 확정",
                            "file": path.name,
                        })
                        attach_matches.append(m)
                continue
        # 입찰참가자격 조항 제목이 없는 짧은 공고문이나 별첨은 전체 본문 스캔
        matches, w = scan_text_for_trades(txt, mode="formal")
        warnings.extend(w)
        for m in matches:
            if m["sub"] not in seen_subs:
                seen_subs.add(m["sub"])
                m.update({
                    "confidence": "medium",
                    "sourceType": "attachment_body",
                    "sourceLabel": "공고문 본문 확인",
                    "file": path.name,
                })
                attach_matches.append(m)

    if attach_matches:
        return _build_result(attach_matches, warnings, extracted_files)

    # 3순위: 개찰결과 공고명·구분 키워드 추정
    fallback_text = " ".join(x for x in (bid_title, bid_category) if x)
    if fallback_text.strip():
        matches, w = scan_text_for_trades(fallback_text, mode="formal")
        if not matches:
            matches, w = scan_text_for_trades(fallback_text, mode="title")
        warnings.extend(w)
        if matches:
            for m in matches:
                m.update({
                    "confidence": "low",
                    "sourceType": "title_guess",
                    "sourceLabel": "공고명 추정",
                    "file": None,
                })
            warnings.append("상세공고·붙임 공고문 없이 공고명 키워드로 추정한 결과입니다. 실제 입찰공고문의 입찰참가자격을 반드시 확인하세요.")
            return _build_result(matches, warnings, extracted_files)

    warnings.append("공종을 자동 판별하지 못했습니다. --sub로 공종을 지정하거나 전체 공종으로 조회하세요.")
    return _build_result([], warnings, extracted_files)


def _build_result(trades, warnings, extracted_files):
    # 중복 경고 제거 (순서 유지)
    uniq_warnings = list(dict.fromkeys(warnings))
    recommended = [t["sub"] for t in trades[:3]]
    if len(trades) > 3:
        uniq_warnings.append(
            f"판별된 공종이 {len(trades)}개입니다. 조회기 필터는 최대 3개까지 선택 가능하므로 상위 3개({', '.join(recommended)})를 추천했습니다."
        )
    overall = "none"
    if trades:
        ranks = {"high": 3, "medium": 2, "low": 1}
        best = max(trades, key=lambda t: ranks.get(t["confidence"], 0))
        overall = best["confidence"]
    return {
        "ok": len(trades) > 0,
        "confidence": overall,
        "recommendedSubs": recommended,
        "trades": trades,
        "filesRead": extracted_files,
        "warnings": uniq_warnings,
    }


def render_markdown(res):
    lines = ["### 입찰 공종 자동 판별 결과"]
    if not res["trades"]:
        lines.append("- 판별된 공종이 없습니다.")
    else:
        lines.append(f"- **추천 공종 필터**: {', '.join(res['recommendedSubs'])}")
        lines.append("")
        lines.append("| 대분류 | 표준 공종(중분류) | 판별 단계 | 매칭 표현 | 근거 |")
        lines.append("|---|---|---|---|---|")
        for t in res["trades"]:
            src = f"{t['sourceLabel']}" + (f" ({t['file']})" if t.get("file") else "")
            ev = t["evidence"].replace("|", "\\|")
            lines.append(f"| {t['cat']} | {t['sub']} | {src} | `{t['matchedKeyword']}` | {ev} |")
    if res["warnings"]:
        lines.append("")
        for w in res["warnings"]:
            lines.append(f"- ⚠ {w}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bid-json", type=Path, help="fetch_bid_result.js 결과 JSON 경로")
    ap.add_argument("--notice-text", action="append", default=[], help="입찰공고 상세 화면 텍스트(업종제한 등)")
    ap.add_argument("--notice-file", type=Path, action="append", default=[], help="입찰공고 상세 텍스트/HTML 파일")
    ap.add_argument("--attachment", type=Path, action="append", default=[], help="공고 붙임파일(PDF/HWPX/HWP/DOCX/TXT)")
    ap.add_argument("--title", default=None, help="공고명 직접 입력 (3순위 추정용)")
    ap.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = ap.parse_args()

    bid_data = None
    if args.bid_json:
        if not args.bid_json.exists():
            raise SystemExit(f"오류: bid JSON 파일 없음: {args.bid_json}")
        bid_data = json.loads(args.bid_json.read_text(encoding="utf-8"))

    notice_texts = list(args.notice_text)
    for nf in args.notice_file:
        txt, _ = extract_file_text(nf)
        if txt:
            notice_texts.append(txt)

    res = detect_trades(
        notice_texts=notice_texts,
        attachments=args.attachment,
        bid_json=bid_data,
        title=args.title,
    )
    if args.format == "json":
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(res))


if __name__ == "__main__":
    main()
