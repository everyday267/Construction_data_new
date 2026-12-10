# Construction_data_new — 건설업 시공능력평가 통합 조회

6개 대분류(종합건설·전문건설·기계설비·소방설비·전기설비·정보통신)의 시공능력평가 데이터를 하나의 표준 스키마로 정규화하고, 약 14.3만 건을 내장한 **단일 HTML 조회기**를 제공합니다.

📄 **상세 명세: [docs/PRD.md](docs/PRD.md)** — 데이터 소스별 획득 방법(협회 엑셀 / KECA 크롤링), 정규화 규칙, 품질 검증, 연간 갱신 절차

## 산출물

`(<연도>) 건설업시공능력평가 조회_v5.html` — 브라우저로 열면 바로 동작 (서버·설치 불필요, 오프라인 가능)

- 업체명 최대 10개 동시 검색 (부분일치), 공종 최대 3개 필터
- 예정가격 입력 시 초과/미달 판정, 컬럼 정렬, 행 제외, CSV 내보내기
- 데이터에 사업자번호가 있으면 컬럼 자동 표시 (없으면 숨김)

## 데이터 흐름

```
협회 원본 5종(RAW_new/, xlsx·csv 혼합) + KECA 크롤링(scripts/crawl_keca.py)
        → scripts/convert_raw.py  (시트·헤더·인코딩 처리 → raw/*.csv 표준 14컬럼)
        → scripts/normalize.py    (단위 통일·순위 재산정·품질 검증 → data/normalized.json)
        → scripts/build_html.py   (→ "(<연도>) 건설업시공능력평가 조회_v5.html")
```

## 빌드 방법

```bash
pip install openpyxl
python scripts/convert_raw.py                # RAW_new/ 원본 → raw/*.csv
python scripts/normalize.py                  # raw/*.csv → data/normalized.json (+검증)
python scripts/build_html.py --year 2026     # → "(2026) 건설업시공능력평가 조회_v5.html"
```

## 업데이트 주기

**매년 8월 2일** (시공능력평가 연간 공시 직후). GitHub Actions가 해당일에 갱신 체크리스트 이슈를 자동 생성합니다 (`.github/workflows/annual-update-reminder.yml`). 절차는 PRD §9 참고.

## 개찰결과 PDF 메일 발송 (LH · 나라장터)

Claude에게 "LH 2604209 개찰결과 김과장(abc@회사.com)에게 보내줘" 또는 "나라장터 R26BK01883284 개찰결과 보내줘"라고 하면, 사이트 개찰결과 화면에서 **예정가격**을 확인하고 **[인쇄] 화면 PDF**를 첨부해 Gmail로 보냅니다 (API 미사용).

```bash
node scripts/bid_result/fetch_bid_result.js lh  2604209         # 직접 실행: 값 + PDF만 받기
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284
```

상세: [docs/bid_result.md](docs/bid_result.md) · 절차서: `.claude/skills/bid-result-mail/SKILL.md`

## 공사이행보증 개별할인 견적 관리대장 (엑셀 템플릿)

`templates/공사이행보증_할인견적_관리대장.xlsx` — 어느 고객에게 어느 건에서 몇 % 할인했고, 인수했는지 / 어느 공제조합에 얼마 차이로 이탈했는지를 1행 1건으로 쌓는 대장.

| 시트 | 내용 |
|---|---|
| 견적대장 | 입력 시트. 흰 칸 입력, 회색 칸 자동계산(지분 계약금액·보험가입금액·보험일수·할인후 보험료·가격차·연환산요율), 드롭다운 |
| 고객이력조회 | 사업자등록번호를 넣으면 그 고객의 과거 견적·할인율·결과 목록 |
| 분석 | 인수율(인수 ÷ (인수+이탈)), 등급×할인율 구간별 인수율, 경쟁사별 가격차·요율, 사유코드 분포 |
| 코드표 | 드롭다운 목록(결과·경쟁사·사유코드 등) + 보험일수 가산일 설정 |
| 작성기준 | 결과 정의, 계산식, 컬럼별 작성 기준 |

```bash
python scripts/build_quote_log.py      # 템플릿 다시 만들기 (예시 3행 포함)
```

> 고객별 할인율·경쟁사 보험료는 영업 기밀이므로 **작성본은 이 저장소에 커밋하지 않는다.** 저장소에는 빈 템플릿과 생성 스크립트만 둔다.

## 폴더 구조

| 경로 | 내용 |
|---|---|
| `docs/PRD.md` | 제품 요구사항 문서 (소스 명세·크롤링 방법·정규화 규칙) |
| `RAW_new/` | 협회 제공 원본 파일 (xlsx·csv) |
| `raw/` | 소스별 표준 raw CSV 6개 |
| `scripts/` | 크롤러·정규화·빌드 스크립트, HTML 템플릿 |
| `scripts/bid_result/` | 개찰결과 PDF 수집기 (LH·나라장터) |
| `.claude/skills/bid-result-mail/` | 개찰결과 메일 발송 절차 (Claude용) |
| `templates/` | 공사이행보증 할인견적 관리대장 엑셀 템플릿 (생성: `scripts/build_quote_log.py`) |
| `data/` | 파이프라인 중간 산출물 (git 미추적) |
| `dataset-map.json` | 데이터셋 메타 정보 |
| `(<연도>) 건설업시공능력평가 조회_v5.html` | 최종 산출물 |
| `not_in_use/` | 구버전 보관 |
