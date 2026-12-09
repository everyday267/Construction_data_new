# 개찰결과 PDF 수집·메일 발송 (LH e-Bid · 나라장터)

| 항목 | 내용 |
|---|---|
| 목적 | 개찰결과의 **예정가격** 확인 + 그 근거로 발주처 사이트 **개찰결과 인쇄본(PDF)** 을 메일에 첨부해 송부 |
| 방식 | API 미사용. 사람이 화면에서 하는 순서(검색 → 개찰결과 열기 → 인쇄)를 헤드리스 크롬(Playwright)으로 재현 |
| 실행 | Claude에게 "LH 2604209 개찰결과 김과장(abc@회사.com)에게 보내줘" → 스킬 `.claude/skills/bid-result-mail` 이 처리 |
| 스크립트 | `scripts/bid_result/fetch_bid_result.js` (+ `lh.js`, `g2b.js`, `common.js`) |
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

산출: `LH_<공고번호>-<차수>_개찰결과내역서.pdf` — "개찰결과내역서"(기본정보·복수예비가격·개찰결과 전체, LH 로고)

> 이 PDF는 한글 글꼴을 내장하지 않고 표준 한국어 글꼴(UniKS-UCS2-H)을 참조한다. 한글 Windows의 Acrobat·크롬·Edge에서는 정상 표시된다.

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

산출: `나라장터_<공고번호>-<차수>_예비가격산정결과(예정가격).pdf`, `나라장터_<공고번호>-<차수>_개찰결과.pdf`

> 나라장터 [인쇄하기]는 브라우저 인쇄창(`window.print`)을 여는 방식이다. 사람은 크롬 인쇄창에서 "PDF로 저장"을 고르고, 스크립트는 같은 화면을 크롬 엔진의 PDF 저장(`page.pdf`)으로 만든다.

## 3. 직접 실행

```bash
node scripts/bid_result/fetch_bid_result.js lh  2604209                 # 차수 자동(최신)
node scripts/bid_result/fetch_bid_result.js lh  2604209-01              # 차수 지정
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284           # 최근 6개월 개찰분에서 검색
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284-000 --months 3 --out ./out
node scripts/bid_result/fetch_bid_result.js g2b --name "고양탄현 A-3BL 아파트 건설공사 2공구"   # 공고명 검색
node scripts/bid_result/fetch_bid_result.js lh  --name "남양주진접2 A-1BL 아파트 가스시설공사"
```

- `--name`: 사이트 검색 화면의 공고명 칸으로 검색한다. 공고명이 정확히 같은 행을 우선하고, 서로 다른 공고번호가 둘 이상 걸리면 고르지 않고 `AMBIGUOUS`(종료코드 2)로 후보 목록을 돌려준다. 결과 JSON의 `matchedBy`가 `name`/`number`, `raw.nameCandidates`에 공고명 부분 일치 행.

- 기본 저장 폴더: `data/bid_result/<사이트>_<공고번호>_<날짜_시각>/` (git 미추적) — PDF + `result.json`
- stdout 결과 JSON 주요 필드: `ok`, `site`, `bidNo`, `bidOrd`, `title`, `openedAt`, **`plannedPrice`**(예정가격, 원), `basePrice`, `designPrice`(LH), `agency`/`demandAgency`(나라장터), `files[]`(`path`, `name`, `sha256`, `textCheck`)
- 종료코드: `0` 성공 / `2` 공고 없음·입력 오류·공고명 후보 여러 건 / `3` 유찰·비공개·미개찰 / `1` 기타(네트워크 등 — 다시 실행)
- 네트워크가 불안정해 단계별로 재시도한다(첫 화면 4회, 전체 흐름 3회). 공고 없음·유찰처럼 다시 해도 같은 결과는 재시도하지 않는다.

## 4. 환경 요건

| 항목 | 내용 |
|---|---|
| 런타임 | Node.js + `playwright` (Chromium). 클라우드 세션엔 기본 설치. 로컬 PC는 `npm i playwright && npx playwright install chromium` |
| PDF 대조(선택) | `python3` + `pypdf`. 없으면 `textCheck.checked=false` 로 표시되고 Claude가 PDF를 직접 열어 확인 |
| 네트워크 허용 | `ebid.lh.or.kr`, `www.g2b.go.kr`, `sso.g2b.go.kr` (클라우드 환경 "Dd"에 2026-12-07 추가함) |
| 메일 | Claude 세션에 연결된 Gmail 커넥터 (별도 SMTP 설정 없음) |

## 5. 사이트가 바뀌어 깨질 때

| 증상 (stderr 로그) | 원인 후보 | 고칠 곳 |
|---|---|---|
| `form[name="sform"]` 대기 시간 초과 | LH 목록 화면 개편 | `lh.js` `searchList()` |
| `input[value="출력"]` / `input.btnPRINT` 대기 초과 | LH 출력 버튼·OZ 뷰어 변경 | `lh.js` 출력 단계 |
| `나라장터 첫 화면을 열지 못했습니다` | 접속 불안정 또는 메인 개편 | 다시 실행 → 반복되면 `g2b.js` `SEL.gnbBid` |
| 메뉴 클릭 후 `ibxBidPbancNo` 대기 초과 | 메뉴 위치 변경 | `g2b.js` `SEL.menuOpeningResult` (입찰 > 입찰개찰/낙찰 > 개찰결과분류조회) |
| `godsBtnRsvePrce` 대기 초과 / 예정가격 못 읽음 | 개찰결과 화면·팝업 구조 변경 | `g2b.js` `SEL.rsveViewBtn`, `SEL.rsvePopup`, `RSVE_KEYS` |
| `공고번호 불일치` | 다른 공고가 열림 (검색 조건 미반영) | 메일 발송 금지. 다시 실행, 반복되면 검색 단계 점검 |

나라장터 화면 요소 ID(`mf_wfm_container_…`)는 WebSquare가 붙인 것이라 개편 때 바뀔 수 있다. 바뀌면 개찰결과분류조회 화면을 열어 새 ID를 확인해 `SEL`만 고치면 된다.

## 6. 한계

- 나라장터: 개찰일 기준 최근 6개월 안의 공고만 찾는다(화면 기간 선택지 한도). 개찰결과 PDF ①은 화면 기본 표시분(10건)만 담는다. 예정가격 증빙은 PDF ②.
- LH: 최근 2년 개찰분에서 찾는다. 일반 개찰결과(`TenderOpenDetailCmd`) 화면 기준이며, 배정심사·기술제안 등 다른 화면으로 열리는 공고는 출력 리포트가 다를 수 있다.
- 비로그인 조회라 담당자 성명 등은 사이트가 비식별 처리한 그대로 찍힌다.
