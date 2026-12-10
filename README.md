# Construction_data_new — 건설업 시공능력평가 통합 조회 & 개찰결과 수집

6개 대분류(종합건설·전문건설·기계설비·소방설비·전기설비·정보통신)의 시공능력평가 데이터를 하나의 표준 스키마로 정규화해 약 14.5만 건을 내장한 **단일 HTML 조회기**를 제공하고, 발주처 개찰결과 PDF 수집 및 시공능력평가액 대조를 지원합니다.

📄 **상세 명세**: [docs/PRD.md](docs/PRD.md) (시공능력 데이터 파이프라인) · [docs/bid_result.md](docs/bid_result.md) (개찰결과 수집·대조)

## 산출물

`(<연도>) 건설업시공능력평가 조회_v5.html` — 브라우저로 열면 바로 동작 (서버·설치 불필요, 오프라인 가능, 경량 압축 약 11.6MB)

- 업체명 최대 10개 동시 검색 (부분일치 · `(주)`/주식회사/공백 무시 정규화 · 여러 줄 일괄 붙여넣기)
- 공종 최대 3개 필터, 등록번호 컬럼 표시, 컬럼 정렬, 행 제외(정렬·CSV 반영), **`[인쇄 / PDF]`**(A4 가로), CSV 내보내기
- 비교 기준금액 입력(`백만원` / `원` 단위 전환) 시 충족/미달·배수·차액 자동 판정
- 데이터에 사업자번호가 있으면 컬럼 자동 표시 (없으면 숨김)

## 데이터 흐름

```
협회 원본 5종(RAW_new/, xlsx·csv 혼합) + KECA 크롤링(scripts/crawl_keca.py → scripts/convert_electrical.py)
        → scripts/convert_raw.py      (시트·헤더 검증·인코딩 처리 → raw/*.csv 표준 14컬럼)
        → scripts/normalize.py        (단위 통일·공동순위 재산정·품질 검증 Q1~Q6 → data/normalized.json)
        → scripts/build_html.py       (배열 압축 인코딩 → "(<연도>) 건설업시공능력평가 조회_v5.html")
```

## 설치 및 빌드

```bash
pip install -r requirements.txt
npm install                                      # 개찰결과 수집·HTML 캡처 사용 시 (Playwright)

python3 scripts/convert_raw.py                   # RAW_new/ 원본 → raw/*.csv
python3 scripts/convert_electrical.py            # data/keca/keca_result.csv → raw/electrical.csv
python3 scripts/normalize.py                     # raw/*.csv → data/normalized.json (+Q1~Q6 검증)
python3 scripts/build_html.py --year 2026        # → "(2026) 건설업시공능력평가 조회_v5.html"
```

## 테스트

```bash
python3 -m unittest discover -s tests -p "test_*.py"   # 파이프라인·원스톱 대조 테스트
npm test                                               # 개찰결과 유틸·CLI·캡처 검증 테스트
```

## 업데이트 주기

**매년 8월 2일** (시공능력평가 연간 공시 직후). GitHub Actions가 해당일에 갱신 체크리스트 이슈를 자동 생성합니다 (`.github/workflows/annual-update-reminder.yml`). 절차는 PRD §9 참고.

## 개찰결과 PDF 수집 · 시공능력 원스톱 대조 · 메일 발송

Claude에게 "LH 2604209 개찰결과 김과장(abc@회사.com)에게 보내줘", "나라장터 R26BK01883284 개찰결과랑 현대건설 시공능력 확인해서 보내줘"처럼 말하면(공고번호나 공고명), 사이트 화면에서 비교 기준 금액(나라장터: 추정금액, LH·도로공사: 예정가격)과 **[인쇄] PDF**를 받고, 필요 시 **시공능력 HTML 확인화면(PDF·PNG)**까지 함께 첨부해 Gmail로 보냅니다 (API 미사용).

```bash
# 1) 개찰결과 기준금액 + PDF 수집
node scripts/bid_result/fetch_bid_result.js lh  2604209
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284
node scripts/bid_result/fetch_bid_result.js ex  202607709

# 2) 공종 자동 판별 (상세공고 업종제한 · 붙임파일 PDF/HWPX/HWP/DOCX · 공고명)
python3 scripts/detect_trade.py --bid-json data/bid_result/.../result.json --attachment 입찰공고문.hwpx

# 3) 수집 결과(또는 직접 입력 금액) ↔ 시공능력평가액 원스톱 대조 (--auto-sub / --attachment 연동)
python3 scripts/check_capability.py --bid-json data/bid_result/.../result.json --company "삼성물산:60" --company "현대건설:40" --auto-sub
python3 scripts/check_capability.py --amount 150000000000 --company "현대건설" --sub 토목건축

# 4) 시공능력 HTML 확인화면 자동 캡처 (PDF + PNG 동시 생성, 메일 첨부용)
node scripts/bid_result/capture_capability_html.js --bid-json data/bid_result/.../result.json --company "삼성물산" --company "현대건설" --attachment 입찰공고문.hwpx --format both
```

상세: [docs/bid_result.md](docs/bid_result.md) · 절차서: `.claude/skills/bid-result-mail/SKILL.md`

## 폴더 구조

| 경로 | 내용 |
|---|---|
| `docs/PRD.md` | 제품 요구사항 문서 (소스 명세·크롤링 방법·정규화 규칙) |
| `docs/bid_result.md` | 개찰결과 PDF 수집·공종 판별·시공능력 대조 명세 |
| `RAW_new/` | 협회 제공 원본 파일 (xlsx·csv) |
| `raw/` | 소스별 표준 raw CSV 6개 (`electrical.csv` 포함) |
| `scripts/` | 크롤러·정규화·HTML 빌드·공종 자동 판별(`detect_trade.py`)·원스톱 대조(`check_capability.py`), HTML 템플릿 |
| `scripts/bid_result/` | 개찰결과 PDF 수집기 (LH·나라장터·한국도로공사) 및 HTML 캡처(`capture_capability_html.js`) |
| `.claude/skills/bid-result-mail/` | 개찰결과 메일 발송 절차 (Claude용) |
| `tests/` | 파이프라인·대조기·개찰결과 유틸 단위 테스트 |
| `data/` | 파이프라인 중간 산출물 (git 미추적) |
| `dataset-map.json` | 데이터셋 메타 정보 (2026년 기준) |
| `(<연도>) 건설업시공능력평가 조회_v5.html` | 최종 산출물 |
| `not_in_use/` | 구버전 보관 |
