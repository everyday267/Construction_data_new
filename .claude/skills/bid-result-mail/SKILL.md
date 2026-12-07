---
name: bid-result-mail
description: LH(e-Bid)·나라장터 개찰결과를 공고번호로 조회해 예정가격을 확인하고, 사이트 [인쇄] 화면을 PDF로 받아 메일에 첨부해 보낸다. "LH 2604209 개찰결과 OOO에게 보내줘", "나라장터 R26BK01883284 예정가격 메일로", "개찰결과 PDF 첨부해서 송부" 같은 요청에 사용.
---

# 개찰결과 메일 발송

목적: 개찰결과에 나온 **예정가격**을 확인하고, 그 값의 근거로 **발주처 사이트의 개찰결과 인쇄본(PDF)**을 메일에 첨부해 보낸다.
API를 쓰지 않고, 사람이 화면에서 하는 순서(검색 → 개찰결과 열기 → 인쇄)를 헤드리스 브라우저로 그대로 한다.
상세 설명: `docs/bid_result.md`

## 1. 요청에서 정할 것

| 항목 | 판단 기준 |
|---|---|
| 사이트 | 숫자 7자리(예 `2604209`) → **LH** / `R` + 연도2 + 영문2 + 숫자8(예 `R26BK01883284`) → **나라장터**. 사용자가 사이트를 말하면 그것을 따른다. |
| 차수 | `2604209-01`, `R26BK01883284-001`처럼 붙어 있으면 그 차수. 없으면 스크립트가 고른다(LH 최신 차수, 나라장터 개찰완료 행). |
| 받는 사람 | 사용자가 준 주소만 쓴다. **주소가 없으면 추측하지 말고 물어본다.** 참조(cc)도 마찬가지. |
| 보내기 vs 초안 | "보내줘/송부/발송" → 바로 발송. "초안", "확인하고 보낼게" 등 → Gmail 초안만 만든다. |

## 2. 조회·PDF 받기

```bash
node scripts/bid_result/fetch_bid_result.js lh  2604209          # LH (약 30초~1분)
node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284    # 나라장터 (2~8분, 첫 화면 로딩이 느림)
```

- Bash `timeout`은 900000(15분)으로 준다. 진행 로그는 stderr, 결과 JSON은 stdout.
- 나라장터는 기본으로 개찰일 **최근 6개월** 안에서 찾는다(`--months 1|3|6`). 그보다 오래된 공고는 찾지 못한다고 사용자에게 말한다.
- 종료코드: `0` 성공 / `2` 공고 없음·입력 형식 오류 / `3` 유찰·비공개·미개찰 / `1` 네트워크 등 기타(한 번 더 실행해 본다).

## 3. 보내기 전 확인 (하나라도 어긋나면 보내지 말고 사용자에게 알린다)

1. `ok`가 `true`
2. `bidNo`(와 지정했다면 `bidOrd`)가 요청한 번호와 같다
3. `plannedPrice`(예정가격)가 숫자다
4. 각 `files[].textCheck.ok`가 `true` (PDF 안에 공고번호·예정가격이 실제로 찍혀 있음)
   - `textCheck.checked`가 `false`면 대조를 못 한 것: PDF를 열어(Read) 공고번호·예정가격을 눈으로 확인한 뒤 진행
5. 나라장터에서 `raw.otherRows`가 비어 있지 않으면(같은 공고의 다른 차수·재입찰이 있음) 어느 건을 골랐는지 메일 보내기 전에 사용자에게 알린다.

## 4. 메일 작성·발송 (Gmail 커넥터)

`mcp__Gmail__send_message` (초안이면 `mcp__Gmail__create_draft`)

- **제목**: `[개찰결과] {title} ({siteName} {bidNo}-{bidOrd}) 예정가격 {plannedPrice 천단위 콤마}원`
- **htmlBody**: 아래 표 + 한두 줄 안내. 값이 없는 행은 뺀다. 금액은 천단위 콤마 + "원".

  | 항목 | 값 |
  |---|---|
  | 발주처 시스템 | `siteName` |
  | 공고번호 | `bidNo`-`bidOrd` |
  | 공고명 | `title` |
  | 공고기관 / 수요기관 | `agency` / `demandAgency` (나라장터) |
  | 개찰일시 | `openedAt` |
  | **예정가격** | `plannedPrice` (굵게) |
  | 기초금액 | `basePrice` |
  | 설계가격 | `designPrice` (LH) |
  | 조회 시각 | `fetchedAt`을 한국시간(KST)으로 |

  표 아래: "첨부: 발주처 사이트 개찰결과 화면 인쇄본(PDF) {파일 수}건 — 예정가격 확인 근거" 와 사이트 주소(`sourceUrl`).
- **body**: 같은 내용을 마크다운 없이 평문으로.
- **attachments**: `files`마다
  `{"content": "sha256:{sha256}:{path}", "filename": "{name}", "mimeType": "application/pdf"}`
  (`path`는 절대경로. 나라장터는 예비가격산정결과(예정가격) PDF가 먼저, 개찰결과 PDF가 다음)

## 5. 사용자에게 보고

한두 줄로: 공고명, **예정가격**, 받는 사람, 첨부 파일 이름. 발송했으면 Gmail 링크(`viewUrl`)를 붙인다.
실패했으면 `error` 내용을 그대로 전하고, 메일은 보내지 않았다고 분명히 말한다.

## 환경 요건 (막히면 확인)

- 네트워크 허용 호스트: `ebid.lh.or.kr`, `www.g2b.go.kr`, `sso.g2b.go.kr` (나라장터는 첫 접속 때 SSO 서버를 거침)
- Node.js + Playwright Chromium (클라우드 세션에는 기본 설치). PDF 대조는 `python3` + `pypdf`(없으면 `textCheck.checked=false`).
- 사이트 화면 구조가 바뀌면 `scripts/bid_result/lh.js`, `g2b.js`의 선택자(SEL)를 고쳐야 한다. 증상과 고칠 곳은 `docs/bid_result.md` §5.
