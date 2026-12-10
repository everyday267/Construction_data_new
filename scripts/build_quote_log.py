"""공사이행보증 개별할인 견적 관리대장(엑셀 템플릿) 생성.

    python scripts/build_quote_log.py            # → templates/공사이행보증_할인견적_관리대장.xlsx
    python scripts/build_quote_log.py --out x.xlsx

값을 파이썬으로 계산해 넣지 않고 엑셀 수식으로 넣는다. 사용자가 입력하면 엑셀이 바로 계산한다.
예시 3행(가상 업체)이 들어 있다. 실제 고객 데이터는 이 저장소에 커밋하지 않는다.
"""
import argparse
import datetime as dt
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "templates" / "공사이행보증_할인견적_관리대장.xlsx"

LOG = "견적대장"
CUST = "고객이력조회"
ANAL = "분석"
CODE = "코드표"
GUIDE = "작성기준"

FIRST = 4            # 견적대장 첫 데이터 행
N_PREFILL = 1000     # 수식·서식을 미리 깔아 두는 행 수
LAST = FIRST + N_PREFILL - 1
MAXR = 5000          # 분석·조회 수식이 보는 마지막 행 (행을 늘려도 분석 수정 불필요)
CODE_MAX = 60        # 코드표 목록이 보는 마지막 행

FONT = "맑은 고딕"
F_BASE = Font(name=FONT, size=10)
F_BOLD = Font(name=FONT, size=10, bold=True)
F_WHITE = Font(name=FONT, size=10, bold=True, color="FFFFFF")
F_TITLE = Font(name=FONT, size=13, bold=True)
F_SEC = Font(name=FONT, size=11, bold=True, color="1F4E79")
F_NOTE = Font(name=FONT, size=9, color="595959")
F_CALC = Font(name=FONT, size=10, color="404040")

FILL_CALC = PatternFill("solid", fgColor="EDEDED")
FILL_INPUT = PatternFill("solid", fgColor="FFF2CC")
FILL_HEAD = PatternFill("solid", fgColor="DDEBF7")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT_WRAP = Alignment(horizontal="left", vertical="top", wrap_text=True)

FMT_WON = "#,##0"
FMT_WON_SIGNED = "#,##0;[Red]-#,##0;0"
FMT_PCT = "0.0%"
FMT_PCT_SIGNED = "0.0%;[Red]-0.0%;0.0%"
FMT_PCTP = '0.0%"p"'
FMT_RATE = "0.000%"
FMT_DATE = "yyyy-mm-dd"
FMT_INT = "#,##0"
FMT_TEXT = "@"

# 그룹: (이름, 진한 색, 연한 색)
GROUPS = {
    "식별": ("595959", "E7E6E6"),
    "고객": ("1F4E79", "DDEBF7"),
    "사업": ("2E75B6", "DEEAF6"),
    "계약·보험": ("548235", "E2EFDA"),
    "보험료·할인": ("BF8F00", "FFF2CC"),
    "결과": ("C00000", "FCE4D6"),
    "조회용": ("7F7F7F", "EDEDED"),
}

# ── 코드표 ────────────────────────────────────────────────────────────────
# (키, 열, 제목, 항목)
CODE_LISTS = [
    ("result", "A", "결과", ["인수", "이탈", "무산", "인수거절", "진행중"]),
    ("comp", "B", "경쟁사", [
        "건설공제조합", "전문건설공제조합", "기계설비건설공제조합", "전기공사공제조합",
        "정보통신공제조합", "소방산업공제조합", "타 보험사", "미확인"]),
    ("reason", "C", "사유코드", [
        "이탈-보험료", "이탈-조합원 혜택(출자·융자 연계)", "이탈-기존 거래관계", "이탈-발급 편의·속도",
        "이탈-담보·연대보증 조건", "이탈-발주처·대표사 지정", "이탈-기타",
        "인수-가격", "인수-조합 보증한도 부족", "인수-서비스·발급 속도", "인수-거래관계", "인수-기타",
        "무산-고객 미낙찰", "무산-계약포기·사업취소", "거절-심사 기준 미달", "기타"]),
    ("basis", "D", "할인 근거", ["우량등급(정책할인)", "경쟁대응(추가할인)", "거래실적·물량", "기타"]),
    ("grade", "E", "고객등급 ※예시값", ["1등급", "2등급", "3등급", "4등급", "5등급"]),
    ("agtype", "F", "발주처 구분", ["국가기관", "지방자치단체", "공기업·준정부기관", "민간"]),
    ("jv", "G", "공동도급 구분", ["단독", "대표사", "구성원"]),
]
CODE_COL = {k: col for k, col, _, _ in CODE_LISTS}
DAYS_ADD = f"'{CODE}'!$J$3"   # 보험일수 가산일 설정 셀

# ── 견적대장 컬럼 ──────────────────────────────────────────────────────────
# (키, 제목, 그룹, 종류[in/dv/f], 폭, 서식, 드롭다운 목록 키, 작성 기준)
COLS = [
    ("no", "관리번호", "식별", "in", 11, FMT_TEXT, None, "연도-일련번호 (예: 2026-001). 중복 금지"),
    ("qdate", "견적일", "식별", "in", 11, FMT_DATE, None, "고객에게 최초 견적을 낸 날"),
    ("owner", "담당자", "식별", "in", 8, None, None, "영업 담당자"),
    ("cust", "고객명", "고객", "in", 18, None, None, "보험계약자(시공사) 상호"),
    ("biz", "사업자등록번호", "고객", "in", 14, FMT_TEXT, None,
     "000-00-00000 형식으로 통일. 고객별 이력 집계·조회의 기준 (상호 표기가 달라도 같은 고객으로 묶음)"),
    ("grade", "고객등급", "고객", "dv", 9, None, "grade",
     "견적 당시 사내 등급. 나중에 등급이 바뀌어도 고치지 않음 (코드표의 등급은 예시값 — 사내 체계로 교체)"),
    ("jv", "공동도급 구분", "고객", "dv", 9, None, "jv", "단독 / 대표사 / 구성원"),
    ("bidno", "입찰공고번호", "사업", "in", 16, FMT_TEXT, None, "나라장터 R26BK… / LH 7자리 등 사이트 표기 그대로"),
    ("proj", "사업명", "사업", "in", 28, None, None, "공고상 사업명"),
    ("agency", "발주처", "사업", "in", 20, None, None, "발주기관명"),
    ("agtype", "발주처 구분", "사업", "dv", 15, None, "agtype", "국가기관 / 지자체 / 공기업·준정부기관 / 민간"),
    ("total", "총계약금액(원)", "계약·보험", "in", 16, FMT_WON, None, "공동도급이면 전체 계약금액"),
    ("share", "지분", "계약·보험", "in", 7, FMT_PCT, None, "고객 지분율 (단독이면 100%)"),
    ("sharamt", "지분 계약금액(원)", "계약·보험", "f", 16, FMT_WON, None, "자동: 총계약금액 × 지분"),
    ("ratio", "보증비율", "계약·보험", "in", 8, FMT_PCT, None, "계약금액 대비 보험가입금액 비율 (발주처 요구 비율)"),
    ("insamt", "보험가입금액(원)", "계약·보험", "f", 16, FMT_WON, None, "자동: 지분 계약금액 × 보증비율"),
    ("start", "보험 시작일", "계약·보험", "in", 11, FMT_DATE, None, "보험기간 시작일"),
    ("end", "보험 종료일", "계약·보험", "in", 11, FMT_DATE, None, "보험기간 종료일"),
    ("days", "보험일수", "계약·보험", "f", 8, FMT_INT, None,
     "자동: 종료일 − 시작일 + 가산일(코드표 J3, 기본 1 = 양편넣기)"),
    ("base", "기본보험료(원)", "보험료·할인", "in", 14, FMT_WON, None, "사내 산출 시스템의 할인 전 보험료 그대로"),
    ("disc0", "최초 할인율", "보험료·할인", "in", 9, FMT_PCT, None,
     "처음 제시한 할인율. 재견적이 없으면 적용 할인율과 같게. 할인 없으면 0%"),
    ("disc", "적용 할인율", "보험료·할인", "in", 9, FMT_PCT, None, "최종 제시한 할인율. 할인 없으면 0%"),
    ("discadd", "추가 할인폭", "보험료·할인", "f", 9, FMT_PCTP, None, "자동: 적용 할인율 − 최초 할인율 (재견적으로 더 깎아준 폭)"),
    ("prem", "할인후 견적보험료(원)", "보험료·할인", "f", 15, FMT_WON, None, "자동: 기본보험료 × (1 − 적용 할인율), 원 단위 반올림"),
    ("basis", "할인 근거", "보험료·할인", "dv", 18, None, "basis",
     "원래 주는 할인(우량등급)인지, 공제조합 때문에 더 깎은 할인(경쟁대응)인지"),
    ("ourrate", "당사 연환산요율", "보험료·할인", "f", 10, FMT_RATE, None,
     "자동: 할인후 보험료 ÷ 보험가입금액 × 365 ÷ 보험일수. 금액·기간이 다른 건끼리 비교하는 잣대"),
    ("result", "결과", "결과", "dv", 9, None, "result", "인수 / 이탈 / 무산 / 인수거절 / 진행중 (작성기준의 결과 정의 참고)"),
    ("comp", "경쟁사", "결과", "dv", 16, None, "comp", "이탈이면 고객이 선택한 곳. 인수여도 경쟁한 곳을 알면 입력"),
    ("compprem", "경쟁사 보험료(원)", "결과", "in", 15, FMT_WON, None, "이탈이면 필수(확인한 범위에서). 인수면 아는 경우만"),
    ("diff", "가격차(원)", "결과", "f", 13, FMT_WON_SIGNED, None, "자동: 할인후 견적보험료 − 경쟁사 보험료. +면 당사가 비쌈"),
    ("diffpct", "가격차(%)", "결과", "f", 9, FMT_PCT_SIGNED, None, "자동: 가격차 ÷ 경쟁사 보험료"),
    ("comprate", "경쟁사 연환산요율", "결과", "f", 10, FMT_RATE, None, "자동: 경쟁사 보험료 ÷ 보험가입금액 × 365 ÷ 보험일수"),
    ("reason", "사유코드", "결과", "dv", 24, None, "reason", "이탈·인수·무산 사유. 여러 개면 가장 큰 사유 하나, 나머지는 메모"),
    ("rdate", "결과확정일", "결과", "in", 11, FMT_DATE, None, "결과가 확정된 날"),
    ("memo", "메모", "결과", "in", 36, None, None, "사유코드로 못 담는 사정 (조합 제시 조건, 고객 발언 등)"),
    ("lookup", "(조회용)", "조회용", "f", 8, None, None, "숨김 열. 고객이력조회 시트가 사용 — 수정 금지"),
]
C = {key: get_column_letter(i + 1) for i, (key, *_) in enumerate(COLS)}
LASTCOL = C[COLS[-1][0]]


def rng(key, sheet=LOG):
    col = C[key]
    return f"'{sheet}'!${col}${FIRST}:${col}${MAXR}"


def formula(key, r):
    c = {k: f"{v}{r}" for k, v in C.items()}
    if key == "sharamt":
        return f'=IF(OR({c["total"]}="",{c["share"]}=""),"",{c["total"]}*{c["share"]})'
    if key == "insamt":
        return f'=IF(OR({c["sharamt"]}="",{c["ratio"]}=""),"",{c["sharamt"]}*{c["ratio"]})'
    if key == "days":
        return f'=IF(OR({c["start"]}="",{c["end"]}=""),"",{c["end"]}-{c["start"]}+{DAYS_ADD})'
    if key == "discadd":
        return f'=IF(OR({c["disc0"]}="",{c["disc"]}=""),"",{c["disc"]}-{c["disc0"]})'
    if key == "prem":
        return f'=IF(OR({c["base"]}="",{c["disc"]}=""),"",ROUND({c["base"]}*(1-{c["disc"]}),0))'
    if key == "ourrate":
        return (f'=IF(OR({c["prem"]}="",{c["insamt"]}="",{c["days"]}=""),"",'
                f'IFERROR({c["prem"]}/{c["insamt"]}*365/{c["days"]},""))')
    if key == "diff":
        return f'=IF(OR({c["prem"]}="",{c["compprem"]}=""),"",{c["prem"]}-{c["compprem"]})'
    if key == "diffpct":
        return f'=IF({c["diff"]}="","",IFERROR({c["diff"]}/{c["compprem"]},""))'
    if key == "comprate":
        return (f'=IF(OR({c["compprem"]}="",{c["insamt"]}="",{c["days"]}=""),"",'
                f'IFERROR({c["compprem"]}/{c["insamt"]}*365/{c["days"]},""))')
    if key == "lookup":
        b = C["biz"]
        sel = f"'{CUST}'!$B$3"
        return (f'=IF(OR(${b}{r}="",{sel}=""),"",'
                f'IF(${b}{r}={sel},COUNTIF(${b}${FIRST}:${b}{r},{sel}),""))')
    raise KeyError(key)


EXAMPLES = [
    dict(no="예시-001", qdate=dt.date(2026, 11, 2), owner="담당A", cust="예시건설(주)", biz="000-00-00001",
         grade="1등급", jv="대표사", bidno="R26BK00000001", proj="(예시) ○○지구 도로 확장공사",
         agency="(예시) ○○지방국토관리청", agtype="국가기관", total=32_000_000_000, share=0.6, ratio=0.4,
         start=dt.date(2026, 11, 15), end=dt.date(2029, 11, 14), base=46_000_000, disc0=0.10, disc=0.15,
         basis="경쟁대응(추가할인)", result="인수", comp="건설공제조합", compprem=40_500_000,
         reason="인수-가격", rdate=dt.date(2026, 11, 10),
         memo="예시 행 — 행 전체 삭제 후 사용. 조합 제시가 확인 후 10%→15%로 재견적"),
    dict(no="예시-002", qdate=dt.date(2026, 11, 5), owner="담당B", cust="샘플종합건설(주)", biz="000-00-00002",
         grade="2등급", jv="단독", bidno="2600000", proj="(예시) △△ A-1BL 아파트 건설공사",
         agency="(예시) 한국토지주택공사", agtype="공기업·준정부기관", total=18_500_000_000, share=1.0, ratio=0.4,
         start=dt.date(2026, 12, 1), end=dt.date(2028, 5, 31), base=18_000_000, disc0=0.05, disc=0.10,
         basis="우량등급(정책할인)", result="이탈", comp="건설공제조합", compprem=14_800_000,
         reason="이탈-보험료", rdate=dt.date(2026, 11, 20),
         memo="예시 행 — 행 전체 삭제 후 사용. 조합이 당사 최종안보다 낮게 제시"),
    dict(no="예시-003", qdate=dt.date(2026, 11, 12), owner="담당A", cust="예시건설(주)", biz="000-00-00001",
         grade="1등급", jv="구성원", bidno="R26BK00000002", proj="(예시) □□ 하수처리시설 증설공사",
         agency="(예시) □□시", agtype="지방자치단체", total=45_000_000_000, share=0.3, ratio=0.4,
         start=dt.date(2027, 1, 10), end=dt.date(2030, 1, 9), base=30_000_000, disc0=0.10, disc=0.10,
         basis="우량등급(정책할인)", result="무산", reason="무산-고객 미낙찰", rdate=dt.date(2026, 11, 28),
         memo="예시 행 — 행 전체 삭제 후 사용. 고객 미낙찰로 견적 무효"),
]


def style_range(ws, cell_range, *, font=None, fill=None, border=None, align=None, fmt=None):
    for row in ws[cell_range]:
        for cell in row:
            if font: cell.font = font
            if fill: cell.fill = fill
            if border: cell.border = border
            if align: cell.alignment = align
            if fmt: cell.number_format = fmt


def header_row(ws, row, labels, start_col=1, fill=FILL_HEAD):
    for i, label in enumerate(labels):
        cell = ws.cell(row=row, column=start_col + i, value=label)
        cell.font = F_BOLD
        cell.fill = fill
        cell.border = BORDER
        cell.alignment = CENTER


# ── 시트 작성 ──────────────────────────────────────────────────────────────
def build_code(wb):
    ws = wb.create_sheet(CODE)
    ws["A1"] = "코드표 — 견적대장 드롭다운 목록. 각 열 아래 빈칸에 항목을 추가하면 드롭다운에 바로 반영 (중간에 빈칸 두지 말 것)"
    ws["A1"].font = F_BOLD
    header_row(ws, 2, [title for _, _, title, _ in CODE_LISTS])
    for key, col, title, items in CODE_LISTS:
        for i, item in enumerate(items):
            cell = ws[f"{col}{3 + i}"]
            cell.value = item
            cell.font = F_BASE
            cell.border = BORDER
        ws.column_dimensions[col].width = 30 if key == "reason" else 18
        name = f"lst_{key}"
        ref = f"OFFSET('{CODE}'!${col}$3,0,0,MAX(1,COUNTA('{CODE}'!${col}$3:${col}${CODE_MAX})),1)"
        wb.defined_names[name] = DefinedName(name, attr_text=ref)
    ws["E2"].comment = Comment("예시값입니다. 사내 고객등급 체계로 바꿔 쓰세요. 분석 시트 등급표가 이 목록을 따라갑니다.", "관리대장")
    ws["E2"].comment.width = 260

    ws["I2"] = "설정"
    ws["I2"].font = F_BOLD
    ws["I3"] = "보험일수 가산일"
    ws["J3"] = 1
    ws["J3"].fill = FILL_INPUT
    ws["J3"].border = BORDER
    ws["K3"] = "1 = 시작일·종료일 모두 산입(양편넣기), 0 = 한편넣기. 사내 보험료 산출 기준에 맞추세요"
    for ref in ("I3", "J3"):
        ws[ref].font = F_BASE
    ws["K3"].font = F_NOTE
    ws.column_dimensions["H"].width = 3
    ws.column_dimensions["I"].width = 16
    ws.column_dimensions["J"].width = 8
    ws.freeze_panes = "A3"


def build_log(wb):
    ws = wb.active
    ws.title = LOG
    ws["A1"] = ("흰 칸 = 입력   ·   회색 칸 = 자동계산(덮어쓰지 말 것)   ·   드롭다운 목록은 [코드표]에서 추가   ·   "
                "예시-001~003 행은 행 전체 삭제 후 사용   ·   상세 기준은 [작성기준]")
    ws["A1"].font = F_NOTE

    # 2행: 그룹, 3행: 컬럼 제목
    start = 1
    for i in range(1, len(COLS) + 1):
        group = COLS[i - 1][2]
        nxt = COLS[i][2] if i < len(COLS) else None
        if nxt != group:
            dark, _ = GROUPS[group]
            ws.cell(row=2, column=start, value=group)
            if i > start:
                ws.merge_cells(start_row=2, start_column=start, end_row=2, end_column=i)
            for col in range(start, i + 1):
                cell = ws.cell(row=2, column=col)
                cell.fill = PatternFill("solid", fgColor=dark)
                cell.font = F_WHITE
                cell.alignment = CENTER
                cell.border = BORDER
            start = i + 1

    for i, (key, title, group, kind, width, fmt, dv, desc) in enumerate(COLS, start=1):
        _, light = GROUPS[group]
        cell = ws.cell(row=3, column=i, value=title)
        cell.font = F_BOLD
        cell.fill = PatternFill("solid", fgColor=light)
        cell.alignment = CENTER
        cell.border = BORDER
        cell.comment = Comment(desc, "관리대장")
        cell.comment.width = 260
        cell.comment.height = 90
        ws.column_dimensions[C[key]].width = width
    ws.row_dimensions[3].height = 36

    # 데이터 행: 서식 + 수식
    for r in range(FIRST, LAST + 1):
        for key, title, group, kind, width, fmt, dv, desc in COLS:
            cell = ws[f"{C[key]}{r}"]
            cell.border = BORDER
            if fmt:
                cell.number_format = fmt
            if kind == "f":
                cell.value = formula(key, r)
                cell.fill = FILL_CALC
                cell.font = F_CALC
            else:
                cell.font = F_BASE

    for r, ex in enumerate(EXAMPLES, start=FIRST):
        for key, val in ex.items():
            ws[f"{C[key]}{r}"].value = val

    # 드롭다운
    for key, title, group, kind, width, fmt, dv, desc in COLS:
        if kind != "dv":
            continue
        v = DataValidation(type="list", formula1=f"lst_{dv}", allow_blank=True, showErrorMessage=True,
                           errorTitle="목록에 없는 값", error=f"[{title}]은(는) 목록에서 고르세요. 새 항목은 [코드표] 시트에 추가하세요.")
        v.add(f"{C[key]}{FIRST}:{C[key]}{LAST}")
        ws.add_data_validation(v)

    # 결과 색 표시
    res = f"{C['result']}{FIRST}:{C['result']}{LAST}"
    ws.conditional_formatting.add(res, CellIsRule(operator="equal", formula=['"인수"'],
                                                  fill=PatternFill("solid", fgColor="C6EFCE"), font=Font(color="006100")))
    ws.conditional_formatting.add(res, CellIsRule(operator="equal", formula=['"이탈"'],
                                                  fill=PatternFill("solid", fgColor="FFC7CE"), font=Font(color="9C0006")))

    ws.column_dimensions[C["lookup"]].hidden = True
    ws.freeze_panes = f"{C['biz']}{FIRST}"
    ws.auto_filter.ref = f"A3:{LASTCOL}{LAST}"


def build_customer(wb):
    ws = wb.create_sheet(CUST)
    ws["A1"] = "고객이력조회 — 사업자등록번호를 넣으면 그 고객의 과거 견적·할인율·결과가 나옵니다"
    ws["A1"].font = F_TITLE
    ws["A3"] = "사업자등록번호"
    ws["A3"].font = F_BOLD
    ws["B3"] = "000-00-00001"
    ws["B3"].number_format = FMT_TEXT
    ws["B3"].fill = FILL_INPUT
    ws["B3"].border = BORDER
    ws["B3"].font = F_BOLD
    ws["C3"] = "← 견적대장과 같은 형식으로 입력 (예시값: 예시건설)"
    ws["C3"].font = F_NOTE

    win, lose, void = (f"'{CODE}'!$A$3", f"'{CODE}'!$A$4", f"'{CODE}'!$A$5")
    biz = rng("biz")
    res = rng("result")
    header_row(ws, 5, ["고객명", "총 견적", "인수", "이탈", "무산", "인수율", "평균 적용할인율", "최근 견적일"])
    sel = "$B$3"
    vals = [
        f'=IF({sel}="","",IFERROR(INDEX({rng("cust")},MATCH({sel},{biz},0)),"(없음)"))',
        f'=IF({sel}="","",COUNTIF({biz},{sel}))',
        f'=IF({sel}="","",COUNTIFS({biz},{sel},{res},{win}))',
        f'=IF({sel}="","",COUNTIFS({biz},{sel},{res},{lose}))',
        f'=IF({sel}="","",COUNTIFS({biz},{sel},{res},{void}))',
        '=IF(N(C6)+N(D6)=0,"",C6/(C6+D6))',
        f'=IF({sel}="","",IFERROR(AVERAGEIFS({rng("disc")},{biz},{sel}),""))',
        f'=IF(N(B6)=0,"",_xlfn.MAXIFS({rng("qdate")},{biz},{sel}))',
    ]
    fmts = [None, FMT_INT, FMT_INT, FMT_INT, FMT_INT, FMT_PCT, FMT_PCT, FMT_DATE]
    for i, (v, f) in enumerate(zip(vals, fmts), start=1):
        cell = ws.cell(row=6, column=i, value=v)
        cell.border = BORDER
        cell.font = F_BASE
        cell.alignment = Alignment(horizontal="center")
        if f:
            cell.number_format = f

    ws["A8"] = "견적 이력 (견적대장 입력 순서, 최대 30건)"
    ws["A8"].font = F_SEC
    hist = [  # (제목, 키, 서식, 폭)
        ("관리번호", "no", None, 14), ("견적일", "qdate", FMT_DATE, 11), ("사업명", "proj", None, 28),
        ("발주처", "agency", None, 16), ("고객등급", "grade", None, 8), ("보험가입금액(원)", "insamt", FMT_WON, 15),
        ("기본보험료(원)", "base", FMT_WON, 13), ("최초 할인율", "disc0", FMT_PCT, 9), ("적용 할인율", "disc", FMT_PCT, 9),
        ("할인후 보험료(원)", "prem", FMT_WON, 13), ("결과", "result", None, 8), ("경쟁사", "comp", None, 14),
        ("경쟁사 보험료(원)", "compprem", FMT_WON, 13), ("가격차(%)", "diffpct", FMT_PCT_SIGNED, 9),
        ("사유코드", "reason", None, 22), ("메모", "memo", None, 36),
    ]
    header_row(ws, 9, ["순번"] + [h[0] for h in hist] + ["(행)"])
    rowcol = get_column_letter(len(hist) + 2)
    ws.column_dimensions["A"].width = 14
    for j, (_, _, _, w) in enumerate(hist, start=2):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.column_dimensions[rowcol].hidden = True
    for k in range(1, 31):
        r = 9 + k
        ws.cell(row=r, column=1, value=k).alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=1).font = F_NOTE
        ws.cell(row=r, column=1).border = BORDER
        ws[f"{rowcol}{r}"] = f'=IFERROR(MATCH($A{r},{rng("lookup")},0),"")'
        for j, (_, key, fmt, _) in enumerate(hist, start=2):
            src = rng(key)
            cell = ws.cell(row=r, column=j,
                           value=f'=IF(${rowcol}{r}="","",IF(INDEX({src},${rowcol}{r})="","",INDEX({src},${rowcol}{r})))')
            cell.border = BORDER
            cell.font = F_BASE
            if fmt:
                cell.number_format = fmt
    ws.freeze_panes = "A10"


def build_analysis(wb):
    ws = wb.create_sheet(ANAL)
    ws["A1"] = "분석 — 견적대장에 입력하면 자동 갱신"
    ws["A1"].font = F_TITLE
    ws["A2"] = "예시 행(예시-001~003)도 집계에 들어갑니다. 실사용 전에 견적대장에서 지우세요."
    ws["A2"].font = F_NOTE
    ws.column_dimensions["A"].width = 32
    for col in "BCDEFGHIJKLM":
        ws.column_dimensions[col].width = 13

    res, disc, grade = rng("result"), rng("disc"), rng("grade")

    # 1. 결과별 현황
    ws["A4"] = "1. 결과별 현황"
    ws["A4"].font = F_SEC
    header_row(ws, 5, ["결과", "건수", "비중", "평균 적용할인율", "평균 추가할인폭", "평균 가격차(%)"])
    for i in range(5):
        r = 6 + i
        ws[f"A{r}"] = f"='{CODE}'!A{3 + i}"
        ws[f"B{r}"] = f"=COUNTIF({res},A{r})"
        ws[f"C{r}"] = f'=IF($B$11=0,"",B{r}/$B$11)'
        ws[f"D{r}"] = f'=IFERROR(AVERAGEIFS({disc},{res},A{r}),"")'
        ws[f"E{r}"] = f'=IFERROR(AVERAGEIFS({rng("discadd")},{res},A{r}),"")'
        ws[f"F{r}"] = f'=IFERROR(AVERAGEIFS({rng("diffpct")},{res},A{r}),"")'
    ws["A11"] = "합계 (결과 입력된 건)"
    ws["B11"] = "=SUM(B6:B10)"
    ws["C11"] = '=IF(B11=0,"",1)'
    style_range(ws, "A6:F11", font=F_BASE, border=BORDER)
    ws["A11"].font = F_BOLD
    for r in range(6, 12):
        ws[f"B{r}"].number_format = FMT_INT
        ws[f"C{r}"].number_format = FMT_PCT
        ws[f"D{r}"].number_format = FMT_PCT
        ws[f"E{r}"].number_format = FMT_PCTP
        ws[f"F{r}"].number_format = FMT_PCT_SIGNED
    ws["A13"] = "인수율 = 인수 ÷ (인수 + 이탈)"
    ws["A13"].font = F_BOLD
    ws["B13"] = '=IF(B6+B7=0,"",B6/(B6+B7))'
    ws["B13"].number_format = FMT_PCT
    ws["B13"].font = Font(name=FONT, size=12, bold=True, color="1F4E79")
    ws["B13"].border = BORDER
    ws["C13"] = "무산·인수거절·진행중은 분모에서 제외 (공제조합과 경쟁한 건만)"
    ws["C13"].font = F_NOTE

    # 2. 고객등급 × 할인율 구간
    ws["A15"] = "2. 고객등급 × 적용할인율 구간별 인수율"
    ws["A15"].font = F_SEC
    ws["A16"] = "왼쪽 = 인수율, 오른쪽 = 표본(인수+이탈 건수). 표본이 3건 미만이면 참고만."
    ws["A16"].font = F_NOTE
    ws["A17"] = "구간 하한 (노란 칸 수정 가능) →"
    ws["A17"].font = F_NOTE
    bands = ["B", "C", "D", "E"]
    for col, lb in zip(bands, [0, 0.05, 0.10, 0.15]):
        ws[f"{col}17"] = lb
        ws[f"{col}17"].number_format = "0%"
        ws[f"{col}17"].fill = FILL_INPUT
        ws[f"{col}17"].border = BORDER
        ws[f"{col}17"].alignment = Alignment(horizontal="center")
    ws["H17"] = "표본 건수 (인수+이탈)"
    ws["H17"].font = F_BOLD
    labels = []
    for i, col in enumerate(bands):
        if i < len(bands) - 1:
            labels.append(f'=TEXT({col}17,"0%")&"~"&TEXT({bands[i + 1]}17,"0%")')
        else:
            labels.append(f'=TEXT({col}17,"0%")&" 이상"')
    header_row(ws, 18, ["고객등급"] + labels + ["전체"])
    header_row(ws, 18, labels + ["전체"], start_col=8)
    win, lose = "$A$6", "$A$7"

    def band_crit(i):
        lo = f'{disc},">="&${bands[i]}$17'
        if i < len(bands) - 1:
            return f'{lo},{disc},"<"&${bands[i + 1]}$17'
        return lo

    grade_rows = list(range(19, 34))   # 15개 등급
    total_row = 34
    for idx, r in enumerate(grade_rows + [total_row]):
        is_total = r == total_row
        if is_total:
            ws[f"A{r}"] = "전체 등급"
            ws[f"A{r}"].font = F_BOLD
            gcrit = ""
        else:
            ws[f"A{r}"] = f"=IF('{CODE}'!E{3 + idx}=\"\",\"\",'{CODE}'!E{3 + idx})"
            gcrit = f"{grade},$A{r},"
        guard = "" if is_total else f'$A{r}="",'
        for i in range(5):  # 4개 구간 + 전체
            crit = (band_crit(i) + ",") if i < 4 else ""
            ncol = get_column_letter(8 + i)
            rcol = get_column_letter(2 + i)
            n = (f"COUNTIFS({gcrit}{crit}{res},{win})+COUNTIFS({gcrit}{crit}{res},{lose})")
            ws[f"{ncol}{r}"] = f'=IF({guard[:-1] if guard else "FALSE"},"",{n})'
            ws[f"{rcol}{r}"] = (f'=IF(OR({guard}N({ncol}{r})=0),"",'
                                f'COUNTIFS({gcrit}{crit}{res},{win})/{ncol}{r})')
            ws[f"{ncol}{r}"].number_format = FMT_INT
            ws[f"{rcol}{r}"].number_format = "0%"
    style_range(ws, f"A19:F{total_row}", font=F_BASE, border=BORDER)
    style_range(ws, f"H19:L{total_row}", font=F_BASE, border=BORDER)
    ws[f"A{total_row}"].font = F_BOLD

    # 3. 경쟁사별
    s3 = 37
    ws[f"A{s3}"] = "3. 경쟁사별 현황"
    ws[f"A{s3}"].font = F_SEC
    ws[f"A{s3 + 1}"] = "가격차(%) = (당사 최종 견적 − 경쟁사) ÷ 경쟁사. +면 당사가 비쌌음. 요율은 연환산."
    ws[f"A{s3 + 1}"].font = F_NOTE
    header_row(ws, s3 + 2, ["경쟁사", "이탈 건수", "인수 건수", "이탈 건\n평균 가격차\n(%)", "이탈 건\n평균 가격차\n(원)",
                            "이탈 건 경쟁사\n평균 요율", "이탈 건 당사\n평균 요율", "인수 건\n평균 가격차\n(%)"])
    ws.row_dimensions[s3 + 2].height = 44
    comp = rng("comp")
    n_comp = 12
    for i in range(n_comp):
        r = s3 + 3 + i
        ws[f"A{r}"] = f"=IF('{CODE}'!B{3 + i}=\"\",\"\",'{CODE}'!B{3 + i})"
        g = f'$A{r}=""'
        ws[f"B{r}"] = f'=IF({g},"",COUNTIFS({comp},$A{r},{res},{lose}))'
        ws[f"C{r}"] = f'=IF({g},"",COUNTIFS({comp},$A{r},{res},{win}))'
        for col, key in (("D", "diffpct"), ("E", "diff"), ("F", "comprate"), ("G", "ourrate")):
            ws[f"{col}{r}"] = f'=IF({g},"",IFERROR(AVERAGEIFS({rng(key)},{comp},$A{r},{res},{lose}),""))'
        ws[f"H{r}"] = f'=IF({g},"",IFERROR(AVERAGEIFS({rng("diffpct")},{comp},$A{r},{res},{win}),""))'
        for col, f in zip("BCDEFGH", [FMT_INT, FMT_INT, FMT_PCT_SIGNED, FMT_WON_SIGNED, FMT_RATE, FMT_RATE, FMT_PCT_SIGNED]):
            ws[f"{col}{r}"].number_format = f
    style_range(ws, f"A{s3 + 3}:H{s3 + 2 + n_comp}", font=F_BASE, border=BORDER)

    # 4. 사유코드별
    s4 = s3 + 3 + n_comp + 2
    ws[f"A{s4}"] = "4. 사유코드별 건수"
    ws[f"A{s4}"].font = F_SEC
    header_row(ws, s4 + 1, ["사유코드", "건수", "평균 적용할인율", "평균 가격차(%)"])
    reason = rng("reason")
    n_reason = 25
    for i in range(n_reason):
        r = s4 + 2 + i
        ws[f"A{r}"] = f"=IF('{CODE}'!C{3 + i}=\"\",\"\",'{CODE}'!C{3 + i})"
        g = f'$A{r}=""'
        ws[f"B{r}"] = f'=IF({g},"",COUNTIF({reason},$A{r}))'
        ws[f"C{r}"] = f'=IF({g},"",IFERROR(AVERAGEIFS({disc},{reason},$A{r}),""))'
        ws[f"D{r}"] = f'=IF({g},"",IFERROR(AVERAGEIFS({rng("diffpct")},{reason},$A{r}),""))'
        ws[f"B{r}"].number_format = FMT_INT
        ws[f"C{r}"].number_format = FMT_PCT
        ws[f"D{r}"].number_format = FMT_PCT_SIGNED
    style_range(ws, f"A{s4 + 2}:D{s4 + 1 + n_reason}", font=F_BASE, border=BORDER)
    ws.freeze_panes = "B4"


def build_guide(wb):
    ws = wb.create_sheet(GUIDE)
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 90
    r = 1
    ws.cell(row=r, column=1, value="작성기준 — 공사이행보증 개별할인 견적 관리대장").font = F_TITLE
    r += 2

    def section(title):
        nonlocal r
        ws.cell(row=r, column=1, value=title).font = F_SEC
        r += 1

    def line(text):
        nonlocal r
        cell = ws.cell(row=r, column=1, value=text)
        cell.font = F_BASE
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        cell.alignment = LEFT_WRAP
        r += 1

    def table(head, rows):
        nonlocal r
        header_row(ws, r, head)
        r += 1
        for row in rows:
            for j, v in enumerate(row, start=1):
                cell = ws.cell(row=r, column=j, value=v)
                cell.font = F_BASE
                cell.border = BORDER
                cell.alignment = LEFT_WRAP
            r += 1
        r += 1

    section("1. 기본 원칙")
    for t in [
        "· 1행 = 1건 (고객 × 입찰공고). 같은 공고에서 공동도급 구성원 여러 곳에 견적을 냈다면 고객별로 각각 한 행.",
        "· 견적을 낸 날 행을 만들고(결과 = 진행중), 결과가 나오면 결과·경쟁사·경쟁사 보험료·사유코드·결과확정일을 채운다.",
        "· 흰 칸만 입력한다. 회색 칸은 자동계산이므로 덮어쓰지 않는다. 숨긴 맨 오른쪽 열(조회용)은 고객이력조회 시트가 쓴다.",
        "· 비율(지분·보증비율·할인율)은 % 로 입력한다 (15% 또는 0.15). 15만 치면 1500%가 된다.",
        "· 드롭다운 항목은 [코드표] 시트 각 열 아래에 추가한다 (중간에 빈칸 없이). 고객등급 목록은 예시값이므로 사내 등급으로 바꾼다.",
        "· 예시 행(관리번호 예시-001~003)은 행 머리글 우클릭 → 삭제로 행 전체를 지우고 쓴다.",
        f"· 수식은 {N_PREFILL:,}건(견적대장 {LAST:,}행)까지 깔려 있다. 넘으면 마지막 행을 복사해 아래로 붙여넣는다 (분석 범위는 {MAXR:,}행까지).",
        "· 고객별 할인율·경쟁사 보험료는 영업 기밀이다. 작성본은 사내 PC·사내 공유폴더에서 관리한다 (GitHub 저장소에는 빈 템플릿만 둔다).",
    ]:
        line(t)
    r += 1

    section("2. 결과 정의")
    table(["결과", "인수율 분모", "정의"], [
        ("인수", "포함", "당사 보증서 발급(계약 체결)"),
        ("이탈", "포함", "고객이 공제조합·타사를 선택. 경쟁사·경쟁사 보험료·사유코드 필수"),
        ("무산", "제외", "고객 미낙찰, 계약 포기, 사업 취소·연기 등 경쟁과 무관하게 건이 없어짐"),
        ("인수거절", "제외", "당사 심사에서 인수 불가 판단"),
        ("진행중", "제외", "결과 미확정"),
    ])

    section("3. 계산식")
    table(["항목", "구분", "식"], [
        ("지분 계약금액", "자동", "총계약금액 × 지분"),
        ("보험가입금액", "자동", "지분 계약금액 × 보증비율"),
        ("보험일수", "자동", "종료일 − 시작일 + 가산일 ([코드표] J3, 기본 1 = 양편넣기. 사내 산출 기준에 맞출 것)"),
        ("추가 할인폭", "자동", "적용 할인율 − 최초 할인율 (재견적으로 더 깎아준 폭, %p)"),
        ("할인후 견적보험료", "자동", "기본보험료 × (1 − 적용 할인율), 원 단위 반올림. 사내 시스템 견적액과 다르면 기본보험료·할인율을 다시 확인"),
        ("연환산요율", "자동", "보험료 ÷ 보험가입금액 × 365 ÷ 보험일수. 금액·기간이 다른 건끼리 당사와 경쟁사 가격을 같은 잣대로 비교"),
        ("가격차", "자동", "할인후 견적보험료 − 경쟁사 보험료 (원), 그 값 ÷ 경쟁사 보험료 (%). +면 당사가 비쌈"),
        ("인수율", "분석", "인수 ÷ (인수 + 이탈). 무산·인수거절·진행중 제외"),
    ])

    section("4. 컬럼별 작성 기준 (견적대장 제목 셀 메모에도 같은 내용)")
    kind_label = {"in": "입력", "dv": "드롭다운", "f": "자동"}
    table(["컬럼", "구분", "작성 기준"], [(t, kind_label[k], d) for _, t, _, k, _, _, _, d in COLS])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    wb = Workbook()
    build_log(wb)
    build_customer(wb)
    build_analysis(wb)
    build_code(wb)
    build_guide(wb)
    wb.active = 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.out)
    print(f"저장: {args.out}")


if __name__ == "__main__":
    main()
