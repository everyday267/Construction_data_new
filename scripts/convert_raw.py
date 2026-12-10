#!/usr/bin/env python3
"""RAW_new/ 원본 파일(협회 엑셀·CSV 혼합) → raw/*.csv 표준 헤더 변환.

사용법:
    pip install -r requirements.txt
    python scripts/convert_raw.py
    python scripts/convert_raw.py --year 2026   # RAW_new에 여러 연도 파일이 섞여 있을 때

원본 → 표준 raw 매핑 (파일 명세: docs/PRD.md §3):
    CAK_*.xlsx (종합건설, 5시트)        → raw/general_construction.csv
    전문건설업*_업종.xlsx (12시트)       → raw/specialty_construction.csv
    *기계설비*가스공사업*.xlsx (1시트)   → raw/mechanical_gas.csv
    CCE_*.xlsx (소방설비)               → raw/fire_protection.csv
    KICA_rank_*.csv (정보통신, CP949)   → raw/ict_communication.csv
    전기설비는 크롤링 산출물이므로 convert_electrical.py가 담당한다.

주의: 종합건설·전문건설·기계설비 원본의 '연번'은 가나다순 일련번호이며 순위가 아닌
경우가 있다. 순위 확정은 normalize.py의 rank_policy가 담당한다 (PRD §6.4).
"""
import argparse
import csv
import glob
import re
import unicodedata
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
RAW_NEW = ROOT / "RAW_new"
RAW_OUT = ROOT / "raw"

HEADER = ["대분류", "중분류", "순위", "상호", "대표자", "소재지", "등록번호",
          "시공능력평가액", "공사실적평가액", "경영평가액", "기술능력평가액",
          "신인도평가액", "건설공사실적", "기술자수"]


def find_file(pattern, year=None):
    """RAW_new에서 파일 찾기 (macOS NFD 파일명 대응: NFC로 정규화해 비교).
    복수 매칭 시 임의 선택을 막고 명시적으로 오류를 낸다."""
    matches = []
    for p in sorted(glob.glob(str(RAW_NEW / "*"))):
        name = unicodedata.normalize("NFC", Path(p).name)
        if re.search(pattern, name):
            matches.append((name, Path(p)))
    if year:
        y2 = str(year)[-2:]
        filtered = [(n, p) for n, p in matches if str(year) in n or f"_{y2}" in n]
        if filtered:
            matches = filtered
    if not matches:
        raise SystemExit(f"오류: RAW_new에서 {pattern!r} 파일을 찾지 못함")
    if len(matches) > 1:
        names = ", ".join(n for n, _ in matches)
        raise SystemExit(f"오류: RAW_new에서 {pattern!r}에 해당하는 파일이 {len(matches)}개입니다 ({names}). 구버전을 정리하거나 --year 옵션을 지정하세요.")
    return matches[0][1]


def fmt(v):
    """셀 값 → 문자열. float 정수(1687.0)는 int로, None은 빈 문자열."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def norm_cell(v):
    return re.sub(r"\s+", "", fmt(v))


def assert_header_contains(ws, header_rows, expected_at, label):
    """헤더 행들의 특정 컬럼 인덱스에 기대 키워드가 있는지 검증한다.
    협회 엑셀 양식이 1열이라도 밀렸을 때 조용한 오염을 방지한다."""
    rows = list(ws.iter_rows(min_row=min(header_rows), max_row=max(header_rows), values_only=True))
    col_texts = {}
    for r in rows:
        for idx, val in enumerate(r):
            if val is not None:
                col_texts[idx] = col_texts.get(idx, "") + norm_cell(val)
    for idx, keyword in expected_at.items():
        actual = col_texts.get(idx, "")
        if keyword not in actual:
            raise SystemExit(f"오류: [{label}] {idx+1}번째 열 헤더에 '{keyword}' 없음 (실제: '{actual}') — 원본 엑셀 컬럼 구조 변경 확인 필요")


def write_csv(name, rows):
    RAW_OUT.mkdir(parents=True, exist_ok=True)
    path = RAW_OUT / name
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    print(f"  ✔ raw/{name}: {len(rows):,}행")


def convert_cak(year=None):
    """종합건설 (대한건설협회). 시트 5개, 헤더 3~5행 병합, 데이터 6행부터.
    컬럼: 순위,상호,대표자,소재지,전화번호,등록번호,시공능력평가액,공사실적,경영,기술능력,신인도,
    [토건 시트: 토목분야액,건축분야액,실적(토목),실적(건축),기술자수] / [기타 시트: 건설공사실적,기술자수]"""
    sheet_to_sub = {"토건": "토목건축공사업", "토목": "토목공사업", "건축": "건축공사업",
                    "산설": "산업환경설비공사업", "조경": "조경공사업"}
    wb = openpyxl.load_workbook(find_file(r"^CAK_", year=year), read_only=True)
    rows = []
    for sheet, sub in sheet_to_sub.items():
        ws = wb[sheet]
        assert_header_contains(ws, (3, 5), {0: "순위", 1: "상호", 5: "등록번호", 6: "시공능력"}, f"CAK/{sheet}")
        for r in ws.iter_rows(min_row=6, values_only=True):
            if not r[1] or not fmt(r[0]):   # 상호·순위 없는 행(빈행/각주) 제외
                continue
            is_togun = sheet == "토건"
            rows.append(["종합건설", sub, fmt(r[0]), fmt(r[1]), fmt(r[2]), fmt(r[3]),
                         fmt(r[5]),                        # 등록번호 (r[4]=전화번호는 표준 미포함)
                         fmt(r[6]), fmt(r[7]), fmt(r[8]), fmt(r[9]), fmt(r[10]),
                         "" if is_togun else fmt(r[11]),   # 건설공사실적 (토건은 토목/건축 분리라 비움)
                         fmt(r[15] if is_togun else r[12])])  # 기술자수
    wb.close()
    write_csv("general_construction.csv", rows)


def convert_specialty(year=None):
    """전문건설 (대한전문건설협회) '_업종' 파일. 업종별 12시트, 헤더 1~3행, 데이터 4행부터.
    컬럼: 연번(가나다순),상호,대표자,소재지,전화번호,등록번호,총액,공사실적,경영,기술능력,신인도,건설공사실적,기술자수,비고
    ※ '_주력분야' 파일은 별도 데이터셋으로 현재 미사용 (PRD §11)."""
    wb = openpyxl.load_workbook(find_file(r"전문건설.*_업종", year=year), read_only=True)
    rows = []
    for ws in wb.worksheets:
        sub = ws.title.strip()
        assert_header_contains(ws, (2, 3), {0: "연번", 1: "상호", 5: "등록번호", 6: "총액"}, f"전문건설/{sub}")
        for r in ws.iter_rows(min_row=4, values_only=True):
            if not r[1] or not fmt(r[0]):
                continue
            rows.append(["전문건설", sub, fmt(r[0]), fmt(r[1]), fmt(r[2]), fmt(r[3]),
                         fmt(r[5]), fmt(r[6]), fmt(r[7]), fmt(r[8]), fmt(r[9]),
                         fmt(r[10]), fmt(r[11]), fmt(r[12])])
    wb.close()
    write_csv("specialty_construction.csv", rows)


def convert_mechanical(year=None):
    """기계설비 (대한기계설비건설협회). 1시트, 헤더 3행, 데이터 4행부터. 원본에 '상호 가나다순' 명시.
    컬럼: 연번,상호,대표자명,소재지,전화번호,건설업등록번호,평가액,공사실적,경영,기술능력,신인도,건설공사실적,보유기술인수,비고"""
    wb = openpyxl.load_workbook(find_file(r"기계설비.*가스공사업", year=year), read_only=True)
    ws = wb.worksheets[0]
    assert_header_contains(ws, (3, 3), {0: "연번", 1: "상호", 5: "등록번호", 6: "시공능력"}, "기계설비")
    rows = []
    for r in ws.iter_rows(min_row=4, values_only=True):
        if not r[1] or not fmt(r[0]):
            continue
        rows.append(["기계설비", "기계설비·가스공사업", fmt(r[0]), fmt(r[1]), fmt(r[2]), fmt(r[3]),
                     fmt(r[5]), fmt(r[6]), fmt(r[7]), fmt(r[8]), fmt(r[9]),
                     fmt(r[10]), fmt(r[11]), fmt(r[12])])
    wb.close()
    write_csv("mechanical_gas.csv", rows)


def convert_fire(year=None):
    """소방설비 (한국소방시설협회) CCE_*.xlsx. 헤더 3행, 데이터 4행부터. 단위: 천원(원본 명시).
    컬럼: 순번,구분,지역,상호,대표자,업종,등록번호,시공능력평가액,전국순위,지역순위
    표준 '순위'에는 전국순위 사용 (순번은 일련번호).
    ※ 전국순위는 업종(전문/일반(전기)/일반(기계))별로 따로 매겨지므로 중분류를 업종별로 분리한다.
    ※ 이 파일은 차원 메타데이터가 깨져 있어(1행으로 보고) reset_dimensions 필요."""
    sub_map = {"전문": "소방시설공사업(전문)",
               "일반(전기)": "소방시설공사업(일반·전기)",
               "일반(기계)": "소방시설공사업(일반·기계)"}
    wb = openpyxl.load_workbook(find_file(r"^CCE_", year=year), read_only=True)
    ws = wb.worksheets[0]
    ws.reset_dimensions()
    assert_header_contains(ws, (3, 3), {3: "상호", 5: "업종", 7: "시공능력", 8: "전국순위"}, "소방설비")
    rows = []
    for r in ws.iter_rows(min_row=4, values_only=True):
        if not r[3] or not fmt(r[8]):
            continue
        sub = sub_map.get(fmt(r[5]), f"소방시설공사업({fmt(r[5])})")
        rows.append(["소방설비", sub, fmt(r[8]), fmt(r[3]), fmt(r[4]), fmt(r[2]),
                     fmt(r[6]), fmt(r[7]), "", "", "", "", "", ""])
    wb.close()
    write_csv("fire_protection.csv", rows)


def convert_kica(year=None):
    """정보통신 (한국정보통신공사협회) KICA_rank_*.csv. CP949(또는 UTF-8) 인코딩.
    컬럼: 순위,등록번호,상호,시공능력평가액(천원). 대표자·소재지 미제공."""
    path = find_file(r"^KICA_rank_.*\.csv$", year=year)
    raw_rows = None
    for enc in ("cp949", "euc-kr", "utf-8-sig"):
        try:
            with open(path, encoding=enc, newline="") as f:
                raw_rows = list(csv.reader(f))
            break
        except UnicodeDecodeError:
            continue
    if raw_rows is None or not raw_rows:
        raise SystemExit(f"오류: {path.name} 인코딩을 판별하지 못했습니다")
    hdr = [norm_cell(c) for c in raw_rows[0]]
    if len(hdr) < 4 or "순위" not in hdr[0] or "상호" not in hdr[2] or "시공능력" not in hdr[3]:
        raise SystemExit(f"오류: [정보통신] 헤더 구조 불일치: {raw_rows[0]}")
    rows = []
    for r in raw_rows[1:]:
        if len(r) < 4 or not r[2].strip():
            continue
        rows.append(["정보통신", "정보통신공사업", r[0].strip(), r[2].strip(), "", "",
                     r[1].strip(), r[3].strip().replace(",", ""), "", "", "", "", "", ""])
    write_csv("ict_communication.csv", rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--year", help="RAW_new에 여러 연도 파일이 있을 때 대상 연도 지정 (예: 2026)")
    args = ap.parse_args()
    print("RAW_new 원본 → raw/ 표준 CSV 변환:")
    convert_cak(args.year)
    convert_specialty(args.year)
    convert_mechanical(args.year)
    convert_fire(args.year)
    convert_kica(args.year)
    print("완료. 다음 단계: python scripts/normalize.py")
