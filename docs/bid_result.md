# 개찰결과 PDF 수집·메일 발송 (LH e-Bid · 나라장터 · 한국도로공사)

| 항목 | 내용 |
|---|---|
| 목적 | 업체 시공능력평가액과 비교할 **기준 금액**(나라장터: 추정금액, LH·도로공사: 예정가격) 확인 + 그 근거로 발주처 사이트 **개찰결과 인쇄본(PDF)** 을 메일에 첨부해 송부 |
| 방식 | API 미사용. 사람이 화면에서 하는 순서(검색 → 개찰결과 열기 → 인쇄)를 헤드리스 크롬(Playwright)으로 재현 |
| 실행 | Claude에게 "LH 2604209 개찰결과 김과장(abc@회사.com)에게 보내줘" → 스킬 `.claude/skills/bid-result-mail` 이 처리 |
| 스크립트 | `scripts/bid_result/fetch_bid_result.js` (+ `lh.js`, `g2b.js`, `ex.js`, `common.js`) |
| 작성 | 2026-12-07 |

---

## 1. 흐름

```
사용자: "<사이트> <공고번호> 개찰결과 <받는사람>에게 보내줘"
   │
   ▼
[1] fetch_bid_result.js  ── 사이트 화면 조작 ──▶  예정가격 등 값 + PDF 파일
   │    · 화면의 공고번호가 요청과 같은지 확인 (다르면 중단)
   │    · PDF 안에 공고번호·예정가격 문자열이 있는지 대조 (textCheck)
   ▼
[2] Claude가 결과 확인 → 메일 본문(예정가격 표) 작성 → Gmail 커넥터로 PDF 첨부 발송
```

## 2. 사이트별 동작

### 2.1 LH e-Bid (`ebid.lh.or.kr`) — 공고번호 숫자 7자리

| 단계 | 화면 / 동작 |
|---|---|
| 1 | 개찰결과조회 `TenderOpenListCmd.dev` — 공고번호 입력, 개찰일자 최근 2년, [검색] |
| 2 | 목록 행 클릭 (`fn_dds_open`) → 상세 `TenderOpenDetailCmd.dev` (유찰·비공개면 사이트가 알림을 띄우고 중단) |
| 3 | 상세의 기본정보 표에서 공고번호·입찰건명·설계가격·**예정가격**·개찰일시·기초금액 읽기 |
| 4 | [출력] → OZ 리포트 뷰어 팝업(`ReportViewCmd.dev`, 리포트 `ozTenderOpenRst.ozr`) |
| 5 | 뷰어 [인쇄] → 인쇄 대화상자 [확인] → 서버가 `ozprint.pdf` 를 내려줌 (사람이 받는 것과 같은 파일) |
| 6 | (기본 활성, `--no-notice`로 생략 가능) 전자입찰공고조회 `BidMasterListCmd.dev` → 해당 공고 상세(`BidConstructDetailListCmd.dev`)에서 **요구면허**·**공동수급 방식** 추출, **입찰공고 상세 PDF** 저장 및 **공고문/입찰안내서 붙임파일** 다운로드 |

산출: `LH_<공고번호>-<차수>_개찰결과내역서.pdf`, `LH_<공고번호>-<차수>_입찰공고상세.pdf`, `LH_<공고번호>-<차수>_붙임_<공고문>.hwp` 등

> 개찰결과내역서 PDF는 한글 글꼴을 내장하지 않고 표준 한국어 글꼴(UniKS-UCS2-H)을 참조한다. 한글 Windows의 Acrobat·크롬·Edge에서는 정상 표시된다.

### 2.2 나라장터 (`www.g2b.go.kr`) — 공고번호 `R26BK01883284` 형식

| 단계 | 화면 / 동작 |
|---|---|
| 1 | 첫 화면 접속(SSO 서버 `sso.g2b.go.kr` 경유) → 공지 팝업 닫기. 이 환경에선 로딩에 30초~2분 |
| 2 | 상단 메뉴 **입찰 > 입찰개찰/낙찰 > 개찰결과분류조회** |
| 3 | 개찰일자 기간 **6개월**(옵션 `--months`) + 입찰공고번호 입력 → [검색] |
| 4 | 해당 공고 행의 진행상태 **[개찰완료]** 클릭 → 개찰결과 화면 |
| 5 | 개찰결과 화면 [인쇄하기] → **PDF ①** (투찰업체 순위표, 화면 기본 10건) |
| 6 | 복수예비가격 및 예정가격 **[보기]** → "예비가격산정결과" 팝업에서 **예정가격**·기초금액 읽기 |
| 7 | 팝업 [인쇄하기] → 인쇄용 새 창 → **PDF ②** (예정가격 증빙, A4 가로) |
| 8 | (기본 활성, `--no-notice`로 생략 가능) 열린 세션 그대로 **입찰 > 입찰공고목록** 이동 → `입찰마감제외` 체크 해제 후 공고번호 검색 → 공고상세에서 **업종제한·허용업종·공동수급방식** 추출, **입찰공고 상세 PDF** 저장 및 공고문/입찰설명서 선별 다운로드(`.hwpx`/`.pdf` 중복 시 `.pdf` 우선) |

산출: `나라장터_<공고번호>-<차수>_개찰결과.pdf`, `나라장터_<공고번호>-<차수>_예비가격산정결과(예정가격).pdf`, `나라장터_<공고번호>-<차수>_입찰공고상세.pdf`, `나라장터_<공고번호>-<차수>_붙임_<공고설명서>.pdf` 등

> 나라장터 [인쇄하기]는 브라우저 인쇄창(`window.print`)을 여는 방식이다. 사람은 크롬 인쇄창에서 "PDF로 저장"을 고르고, 스크립트는 같은 화면을 크롬 엔진의 PDF 저장(`page.pdf`)으로 만든다.

### 2.3 한국도로공사 전자조달 (`ebid.ex.co.kr`) — 공고번호 숫자 9자리 (예 `202607709`)

고속국도 건설공사 등 한국도로공사 발주 공사는 나라장터가 아니라 이 시스템에 있다 (2026-12-10 확인: "서산~영덕선(세종~청주)" 1·3·4공구).

| 단계 | 화면 / 동작 |
|---|---|
| 1 | 첫 화면 접속 → 화면 부품 로딩(약 15초, `body[unresolved]` 해제 대기) |
| 2 | 상단 **입찰 > 공사 > 입찰결과(공사)** (메뉴는 요소 click 이벤트로 연다. 공지 팝업 배경막이 마우스 클릭을 가림) → 공지 팝업 X로 닫기 |
| 3 | 공고번호 또는 공고명 입력, 공고일자 시작일을 12개월 전으로(사이트 최대 1년) → [검색] |
| 4 | 목록은 캔버스 그리드(`sc-grid`)라 글자가 DOM에 없다 → 그리드가 이미 받은 데이터(`getDataProvider().getItems()`)로 행을 읽고, 대상이 첫 행이 되도록 공고번호로 다시 검색 |
| 5 | 첫 행 클릭 → **입찰결과 상세(공사)**: 공고번호·공고일자·공고명·설계금액·추첨예가·**예정가격**·입찰가격 읽기, 공고번호가 요청과 같은지 확인 + (기본 활성) **입찰공고·개요 상세 PDF** 저장 |
| 6 | [입찰실시결과] → "입찰결과" 창: 입찰건명·개찰일시·설계가·예정가격(선정/미선정 예가 15개)·낙찰가격·낙찰자. 상세의 예정가격과 같은지 확인 |
| 7 | 창의 [인쇄] → **PDF** (A4 가로) |
| 8 | (기본 활성, `--no-notice`로 생략 가능) 상세 화면의 첨부파일 그리드(`#gridFile`)에서 공고문/입찰안내서 행을 Raonk 다운로드 팝업으로 저장 |

산출: `한국도로공사_<공고번호>_입찰결과.pdf`, `한국도로공사_<공고번호>_입찰공고및상세.pdf`, `한국도로공사_<공고번호>_붙임_<입찰공고문>.hwp` 등

> 도로공사 [인쇄]는 jQuery `printThis`가 결과표를 숨은 iframe에 복사해 브라우저 인쇄를 부르고 곧 iframe을 지우는 방식이다. 스크립트는 그 iframe 내용을 지워지기 전에 붙잡아 같은 스타일로 PDF를 만든다. 인쇄본에는 **공고번호가 찍히지 않고** 입찰건명·개찰일시만 있다(PDF 대조도 이 둘과 예정가격으로 한다).
> 페이지가 접속 위치 확인용으로 `ipinfo.io`를 부르는데 이 환경에서는 막혀 있다. 동작에는 지장이 없으니 허용하지 않는다.

## 3. 직접 실행

```bash
node scripts/bid_result/fetch_bid_result.js lh  2604209                 # 차수 자동(최신) + 공고상세/공고문 + 공종 자동판별
node scripts/bid_result/fetch_bid_result.js lh  2604209-01 --no-notice  # 개찰결과 PDF만 수집
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284           # 최근 6개월 개찰분에서 검색
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284-000 --months 3 --out ./out
node scripts/bid_result/fetch_bid_result.js g2b --name "고양탄현 A-3BL 아파트 건설공사 2공구"   # 공고명 검색
node scripts/bid_result/fetch_bid_result.js lh  --name "남양주진접2 A-1BL 아파트 가스시설공사"
node scripts/bid_result/fetch_bid_result.js ex  202607709                      # 한국도로공사
node scripts/bid_result/fetch_bid_result.js ex  --name "고속국도 제30호 서산~영덕선(세종~청주) 건설공사(제1공구)" --months 12
```

- `--name`: 사이트 검색 화면의 공고명 칸으로 검색한다. 공고명이 정확히 같은 행을 우선하고, 서로 다른 공고번호가 둘 이상 걸리면 고르지 않고 `AMBIGUOUS`(종료코드 2)로 후보 목록을 돌려준다. 결과 JSON의 `matchedBy`가 `name`/`number`, `raw.nameCandidates`에 공고명 부분 일치 행.
- `--no-notice`: 입찰공고 상세 화면 PDF 및 붙임파일 수집을 생략하고 개찰결과 PDF만 빠르게 받는다.
- **첨부파일 자동 선별 정책 (`common.js` `selectNoticeAttachments`)**: 공고문·입찰안내서·입찰설명서 위주로 최대 3건(개별 10MB·합계 15MB 이하)만 저장하고, 설계도면·시방서·물량내역서·단가산출서·안전보건대장·자기평가표 등은 자동 제외한다. 같은 파일명의 `.hwpx`/`.pdf` 중복 시 `.pdf` 1건만 받는다.

- 기본 저장 폴더: `data/bid_result/<사이트>_<공고번호>_<날짜_시각>/` (git 미추적) — PDF·공고문 붙임파일 + `result.json`
- stdout 결과 JSON 주요 필드: `ok`, `site`, `bidNo`, `bidOrd`, `title`, `openedAt`, **`basis`**(`label`, `amount`), `plannedPrice`, `basePrice`, `designPrice`(LH/도로공사), `agency`/`demandAgency`(나라장터), `files[]`(`path`, `name`, `mimeType`, `sha256`, `textCheck`), **`notice`**(`ok`, `licenseText`, `jointVentureMethod`, `noticePdf`, `attachments[]`, `skippedAttachments[]`), **`tradeDetection`**(`confidence`, `recommendedSubs`, `trades[]`)
- 종료코드: `0` 성공 / `2` 공고 없음·입력 오류·공고명 후보 여러 건 / `3` 유찰·비공개·미개찰 / `1` 기타(네트워크 등 — 다시 실행)
- 네트워크가 불안정해 단계별로 재시도한다(첫 화면 4회, 전체 흐름 3회). 공고 없음·유찰처럼 다시 해도 같은 결과는 재시도하지 않는다.

## 4. 환경 요건

| 항목 | 내용 |
|---|---|
| 런타임 | Node.js + `playwright` (Chromium). 클라우드 세션엔 기본 설치. 로컬 PC는 `npm i playwright && npx playwright install chromium` |
| PDF 대조(선택) | `python3` + `pypdf`. 없으면 `textCheck.checked=false` 로 표시되고 Claude가 PDF를 직접 열어 확인 |
| 네트워크 허용 | `ebid.lh.or.kr`, `www.g2b.go.kr`, `sso.g2b.go.kr` (클라우드 환경 "Dd"에 2026-12-07 추가), `ebid.ex.co.kr` (2026-12-10 추가) |
| 메일 | Claude 세션에 연결된 Gmail 커넥터 (별도 SMTP 설정 없음) |

## 5. 사이트가 바뀌어 깨질 때

| 증상 (stderr 로그) | 원인 후보 | 고칠 곳 |
|---|---|---|
| `form[name="sform"]` 대기 시간 초과 | LH 목록 화면 개편 | `lh.js` `searchList()` / `collectLhNotice()` |
| `input[value="출력"]` / `input.btnPRINT` 대기 초과 | LH 출력 버튼·OZ 뷰어 변경 | `lh.js` 출력 단계 |
| `나라장터 첫 화면을 열지 못했습니다` | 접속 불안정 또는 메인 개편 | 다시 실행 → 반복되면 `g2b.js` `SEL.gnbBid` |
| 메뉴 클릭 후 `ibxBidPbancNo` 대기 초과 | 메뉴 위치 변경 | `g2b.js` `SEL.menuOpeningResult` / `SEL.menuNoticeList` |
| `godsBtnRsvePrce` 대기 초과 / 예정가격 못 읽음 | 개찰결과 화면·팝업 구조 변경 | `g2b.js` `SEL.rsveViewBtn`, `SEL.rsvePopup`, `RSVE_KEYS` |
| 나라장터 `notice.ok: false` / 첨부파일 미수집 | 입찰공고목록 검색·첨부 테이블 ID 변경 | `g2b.js` `SEL.notice*`, `collectG2bNotice()` |
| `공고번호 불일치` | 다른 공고가 열림 (검색 조건 미반영) | 메일 발송 금지. 다시 실행, 반복되면 검색 단계 점검 |
| `검색 칸(…)을 찾지 못했습니다` | 도로공사 검색 화면 라벨(공고번호·공고명·공고일자) 변경 | `ex.js` `search()` |
| `입찰결과 상세(공고번호 …)가 열리지 않았습니다` | 도로공사 그리드 행 높이·위치 변경 | `ex.js` `openFirstRow()`의 헤더 높이 후보 |
| `인쇄 내용을 붙잡지 못했습니다` | 도로공사 인쇄 방식(printThis) 변경 | `ex.js` [인쇄] 단계 |
| 도로공사 붙임파일 다운로드 실패 | `#gridFile` 또는 Raonk 팝업 구조 변경 | `ex.js` `downloadExAttachments()` |

나라장터 화면 요소 ID(`mf_wfm_container_…`)는 WebSquare가 붙인 것이라 개편 때 바뀔 수 있다. 바뀌면 개찰결과분류조회·입찰공고목록 화면을 열어 새 ID를 확인해 `SEL`만 고치면 된다.

## 6. 비교 기준 금액

| 사이트 | 기준 금액 (결과 JSON `basis`) | 결정 |
|---|---|---|
| 나라장터 | 추정금액(공사예정금액) | 아래 근거 조문에 따름 (2026-12-09) |
| LH | 개찰결과 예정가격 | 부서 업무관행 (2026-12-10) |
| 한국도로공사 | 입찰결과 예정가격 | 부서 업무관행 (2026-12-10) — 화면에 추정금액·관급자재 없음(설계금액·예정가격만) |

나라장터 기준을 추정금액으로 정한 근거:

| 금액 | 정의 | 근거 |
|---|---|---|
| 추정금액 | 추정가격 + 부가가치세 + 관급재료 가격 | 국가계약법 시행규칙 제2조제2호 |
| 공사예정금액 (건산법) | 1건 공사 금액, 발주자가 제공하는 재료의 시장가격·운임 포함 | 건설산업기본법 시행령 제8조제1항 |
| 추정가격 | 예산 등을 기준으로 산정, 공사는 관급자재 제외 | 국가계약법 시행령 제2조제1호, 제7조 |
| 예정가격 | 낙찰자·계약금액 결정 기준. 기초금액 ±범위 복수예비가격 중 추첨 4개 평균 | 국가계약법 제8조의2 |

- 시공능력으로 입찰참가를 제한할 때 기준은 추정가격의 1배 이내이되, 건설산업기본법처럼 시공능력에 관급자재비를 포함하면 추정금액으로 본다 (국가계약법 시행규칙 제25조제2항).
- 나라장터 개찰결과 화면은 이 값을 "공사예정금액(추정금액)"으로 표시한다 → 개찰결과 PDF ①이 근거.
- 입찰참가자격 판단에서는 공동수급체 구성원의 시공능력을 합산하지만(공동계약운용요령 제9조②), 이 도구의 목적은 **개별 업체가 단독으로 공사를 감당할 수 있는지**이므로 합산하지 않고 개별 업체 평가액을 추정금액 전체와 비교한다.
- LH e-Bid는 공고 화면·공고 출력물·개찰결과 어디에도 관급자재·추정금액이 없다(추정가격·부가가치세·설계가격·기초금액만 표시). 확인한 공고 4건 모두 설계가격 = 추정가격 + 부가가치세였다(= 추정금액에서 관급자재만 뺀 값). LH는 부서 업무관행에 따라 개찰결과 예정가격을 기준으로 쓴다. 예정가격은 복수예비가격 추첨 4개 평균이라 기초금액 ±2% 안에서 오르내린다.

## 7. 공종 자동 판별 · 시공능력평가액 원스톱 대조 · HTML 확인화면 캡처

`fetch_bid_result.js`가 수집한 `result.json`에는 이미 `notice`(업종제한 텍스트 + 공고문 붙임파일)와 `tradeDetection`이 포함되어 있으므로, `--auto-sub` 옵션만으로 공종을 자동 연동해 **요약표** 및 **HTML 확인화면(PDF A4 가로 · PNG)**을 생성할 수 있다.

```bash
# ① 공종 자동 판별 단독 실행 (1순위: 상세공고 업종제한 → 2순위: 붙임 공고문 입찰참가자격 → 3순위: 공고명 추정)
python3 scripts/detect_trade.py --notice-text "업종제한: 토목건축공사업(0003)"
python3 scripts/detect_trade.py --bid-json data/bid_result/.../result.json
python3 scripts/detect_eval_industry.py --bid-json data/bid_result/.../result.json   # 평가기준 업종(공고문)

# ② 수치 대조 요약표 (단독 / 공동수급체 지분율 선택, result.json의 공고상세·붙임파일 자동 연동)
python3 scripts/check_capability.py --bid-json data/bid_result/.../result.json --company "삼성물산:60" --company "현대건설:40" --auto-sub
python3 scripts/check_capability.py --bid-json data/bid_result/.../result.json --company "현대건설" --attachment 추가공고문.hwp

# 기준금액 직접 입력 (--amount 원 / --amount-m 백만원)
python3 scripts/check_capability.py --amount 150000000000 --company "현대건설" --sub 토목건축

# ③ 조회기 HTML 확인화면 자동 캡처 (PDF + PNG 동시 저장, 오프라인 동작)
node scripts/bid_result/capture_capability_html.js --bid-json data/bid_result/.../result.json --company "삼성물산:60" --company "현대건설:40" --auto-sub --format both
node scripts/bid_result/capture_capability_html.js --amount 150000000000 --company "현대건설" --sub 토목건축 --format pdf
```

- `detect_trade.py`: 23개 표준 중분류 매핑(구 전문건설 업종명·주력분야·가스시설시공업·한컴 HWP 가운뎃점 유니코드 포함), `전기공사업법` 등 법령명 및 `(...제외)` 괄호 오탐 방지, 입찰참가자격 조항 우선 발췌, 판별 단계(`상세공고 확정`/`공고문 확정`/`공고명 추정`)와 근거 문장을 함께 출력한다.
- `check_capability.py`: 단독이행(`--contract-type standalone`)과 공동수급(`--company` 여러 개 반복)을 모두 지원한다. 공동수급 시 구성원별 단독충족·지분충족·지분 합계(100%) 검증·구성원 단순합산 참고치를 함께 요약하며, 동명이사(서로 다른 대표자·소재지·등록번호)가 여러 건 나오면 주의 경고를 표시한다.
- `capture_capability_html.js`: 로컬 `(<연도>) 건설업시공능력평가 조회_v5.html`을 Playwright로 열어 공고 정보·이행방식(단독/공동수급 구성원)·자동 판별 공종 배너·업체명(최대 10개)·공종·기준금액을 자동 입력·검색한 뒤 `시공능력확인_<라벨>.pdf`(A4 가로)와 `시공능력확인_<라벨>.png`(전체 화면)를 생성한다 (`--format both|pdf|png`).
- `detect_eval_industry.py` (**평가기준 업종**, 2026-12-15): `detect_trade.py`가 '참가 가능한 업종'(입찰참가자격)을 찾는다면, 이 스크립트는 공고문 원문에서 '어느 업종(부문)의 시공능력평가액으로 심사·평가하는가'를 찾는다. `fetch_bid_result.js`가 공종 판별 뒤 자동 실행해 `result.json`의 `evalIndustry`에 기록하고, `check_capability.py --auto-sub`는 이 값(`lookupSubs`)을 가장 먼저 적용한다.

  | 필드 | 내용 | 예 (2026-12 실제 공고) |
  |---|---|---|
  | `industry` → `standardSubs` | 평가·심사 대상 업종 → 23개 표준 공종 | 나라장터 R26BK01729172: 건축공사업 / LH 2604209: 기계설비·가스공사업 / 도로공사 202607709: 토목 → 토목공사업 |
  | `division` | 토목건축공사업 업체를 볼 부문 | "토목건축공사업자의 경우 건축 부문" → 건축부문, "토목건축공사업 업체는 토목분야" → 토목분야 |
  | `lookupSubs` | 대조에 쓸 공종 (`division`이 있으면 토목건축공사업 포함 — 토건 업체가 빠지지 않게) | 건축공사업, 토목건축공사업 |
  | `notes` | 주의 문구 — 조회기 데이터엔 토건 전체 평가액만 있어 부문 비교 시 실제보다 크게 잡힘 | |
  | `targetIndustry` / `capabilityRule` | 원문 문장 (업종을 직접 말하는 문장 우선) / 시공능력 기준 문장 | "심사대상주업종은건축공사업입니다", "시공능력평가액이 해당공사의 추정가격에 미달될 경우 입찰에 참가할 수 없습니다" |
  | `industryAmounts` / `amountLines` | 업종별 추정금액 표 줄 / 추정금액 구성 | "건축공사업 197,182,502,000원(90.5%)…", "추정금액 : 217,768,531,000원【(추정가격)…+(도급자설치관급금액)…】" |

  문장은 기계적으로 자른 값이므로 메일에는 원문 문장을 함께 싣고 사람이 확인한다. 공고문 문구가 새 표현이면 `TARGET_PATTERNS`/`INDUSTRY_CAPTURE`를 보완한다.
- **메일 첨부 목록 자동 생성** (`mailAttachments`, 2026-12-15): `fetch_bid_result.js`가 마지막에 `buildMailAttachments()`(common.js)로 ① 입찰공고 상세 PDF → ② 입찰공고문(평가기준 업종을 뽑은 파일은 `입찰공고문(평가기준 업종 근거)`) → ③ 개찰결과 PDF 순서의 첨부 목록을 만들어 `result.json`에 넣는다. 각 항목의 `gmail`은 Gmail 커넥터 첨부 형식(`sha256:<해시>:<경로>`) 그대로다. 합계가 24MB(Gmail 25MB 한도 여유)를 넘으면 ②의 뒤쪽부터 빼고(근거 파일은 마지막까지 유지) `mailAttachmentsSkipped`에 사유를 남긴다.
- **메일 4종 풀패키지 첨부 순서**: ① 입찰공고 상세 화면 PDF(`notice.noticePdf`) → ② 입찰공고문 붙임파일(`notice.attachments[]`, 공고서·입찰안내서 우선, 대용량 도면/내역서 자동 제외) → ③ 개찰결과 PDF(`files[]`) → ④ 시공능력평가액 확인화면(`시공능력확인_*.pdf`/`.png`).

## 8. 한계

- 나라장터: 개찰일 기준 최근 6개월 안의 공고만 찾는다(화면 기간 선택지 한도). 개찰결과 PDF ①은 화면 기본 표시분(10건)만 담는다. 예정가격 증빙은 PDF ②.
- LH: 최근 2년 개찰분에서 찾는다. 일반 개찰결과(`TenderOpenDetailCmd`) 화면 기준이며, 배정심사·기술제안 등 다른 화면으로 열리는 공고는 출력 리포트가 다를 수 있다.
- 비로그인 조회라 담당자 성명 등은 사이트가 비식별 처리한 그대로 찍힌다.
- **공동수급체 구성원**: 개찰결과에는 공동수급 구성원 전체가 표시되지 않는다(대표사 1곳만 나오거나 비공개). 따라서 검토 대상 업체(단독이행 1개사 또는 공동수급 구성원 전원·지분율)는 사용자가 직접 알려주는 값을 기준으로 전체 조회하며, 동명이사·적용 공종 최종 판단은 대표자·소재지·등록번호와 판별 근거를 확인해 사람이 확정한다.
