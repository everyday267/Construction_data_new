#!/usr/bin/env node
// 개찰결과·입찰공고 PDF 및 공고문 붙임파일 통합 수집기 (LH e-Bid · 나라장터 · 한국도로공사)
// API 없이 사이트 화면의 [인쇄] 결과와 입찰공고 상세 화면 PDF, 공고문/입찰안내서 붙임파일을 수집하고 공종을 자동 판별한다.
//
// 사용법:
//   node scripts/bid_result/fetch_bid_result.js lh  2604209            [--degree 00]
//   node scripts/bid_result/fetch_bid_result.js g2b R26BK01883284      [--ord 000] [--months 6]
//   node scripts/bid_result/fetch_bid_result.js g2b --name "고양탄현 A-3BL 아파트 건설공사 2공구"
//   node scripts/bid_result/fetch_bid_result.js ex  202607709          [--months 12]   (한국도로공사, 공고번호 9자리)
//   (공고번호에 차수를 붙여도 됨: 2604209-00, R26BK01883284-000)
//   --name:      공고명으로 검색. 서로 다른 공고가 둘 이상 걸리면 고르지 않고 종료코드 2(AMBIGUOUS)로 후보를 돌려준다.
//   --no-notice: 입찰공고 상세 PDF 및 공고문 붙임파일 수집 생략 (개찰결과 PDF만 빠르게 받을 때)
//   공통 옵션:   --out <폴더>  (기본: data/bid_result/<사이트>_<공고번호>_<시각>/)
//
// 출력:
//   stdout  → 결과 JSON 한 덩어리 (예정가격/추정금액, files[], notice{noticePdf, attachments, licenseText, jointVentureMethod}, tradeDetection, evalIndustry 등). 진행 로그는 stderr.
//   폴더    → 개찰결과 PDF + 입찰공고상세 PDF + 공고문 붙임파일 + result.json
// 종료코드: 0 성공 / 2 공고 없음·입력 오류 / 3 유찰·비공개·미개찰 / 1 기타 오류(네트워크 등)
//
// 필요: Node.js + playwright(Chromium). 네트워크: ebid.lh.or.kr / www.g2b.go.kr, sso.g2b.go.kr / ebid.ex.co.kr
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { log, buildMailAttachments } = require('./common');
const { fetchLH } = require('./lh');
const { fetchG2B } = require('./g2b');
const { fetchEX } = require('./ex');

function parseArgs(argv) {
  const pos = [];
  const opt = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const k = a.slice(2);
      if (k === 'no-notice') {
        opt[k] = true;
      } else {
        const v = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : 'true';
        opt[k] = v;
      }
    } else pos.push(a);
  }
  return { pos, opt };
}

function usage(msg) {
  if (msg) console.error(msg);
  console.error('사용법: node scripts/bid_result/fetch_bid_result.js <lh|g2b|ex> <공고번호[-차수]> [--degree 00|--ord 000] [--months N] [--no-notice] [--out 폴더]');
  console.error('       node scripts/bid_result/fetch_bid_result.js <lh|g2b|ex> --name "공고명" [...]');
  console.error('       --months: 나라장터 1|3|6 (기본 6), 도로공사 1~12 (기본 12, 공고일자 기준)');
  console.error('       --no-notice: 입찰공고 상세 PDF 및 공고문 붙임파일 수집 생략');
  process.exit(2);
}

function validateInput(site, no, name) {
  if (!no && !name) return '공고번호나 공고명 중 하나는 있어야 합니다';
  if (no) {
    if (site === 'lh' && !/^\d{7}$/.test(no)) return `LH 공고번호는 숫자 7자리입니다: ${no}`;
    if (site === 'g2b' && !/^R\d{2}[A-Z]{2}\d{8}$/.test(no)) return `나라장터 입찰공고번호 형식이 아닙니다 (예: R26BK01883284): ${no}`;
    if (site === 'ex' && !/^\d{9}$/.test(no)) return `한국도로공사 공고번호는 숫자 9자리입니다 (예: 202607709): ${no}`;
  }
  return null;
}

function runAutoTradeDetection(resultJsonPath) {
  const script = path.resolve(__dirname, '..', 'detect_trade.py');
  if (!fs.existsSync(script)) return null;
  for (const py of ['python3', 'python']) {
    try {
      const out = execFileSync(py, [script, '--bid-json', resultJsonPath, '--format', 'json'], {
        encoding: 'utf-8',
        stdio: ['ignore', 'pipe', 'pipe'],
        timeout: 30000,
      });
      return JSON.parse(out);
    } catch (e) {
      if (e && e.code === 'ENOENT') continue;
      log(`자동 공종 판별 실행 실패(계속 진행): ${String(e.message || e).split('\n')[0]}`);
      return null;
    }
  }
  return null;
}

// 공고문 붙임파일에서 평가기준 업종(심사·평가 대상 업종)과 시공능력 기준 문장 추출 (detect_eval_industry.py)
function runEvalIndustry(resultJsonPath) {
  const script = path.resolve(__dirname, '..', 'detect_eval_industry.py');
  if (!fs.existsSync(script)) return null;
  for (const py of ['python3', 'python']) {
    try {
      const out = execFileSync(py, [script, '--bid-json', resultJsonPath], { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 60000 });
      return JSON.parse(out);
    } catch (e) {
      if (e && e.code === 'ENOENT') continue;
      log(`평가기준 업종 추출 실패(계속 진행): ${String(e.stderr || e.message || e).split('\n').filter(Boolean).slice(-1)[0]}`);
      return null;
    }
  }
  return null;
}

(async () => {
  const { pos, opt } = parseArgs(process.argv.slice(2));
  const site = (pos[0] || '').toLowerCase();
  const rawNo = (pos[1] || '').trim().toUpperCase();
  const name = opt.name && opt.name !== 'true' ? opt.name.trim() : null;
  const withNotice = !opt['no-notice'];
  if (!['lh', 'g2b', 'ex'].includes(site) || (!rawNo && !name)) usage();
  const [no, ordFromNo] = rawNo ? rawNo.split('-') : [null, null];

  const badInputMsg = validateInput(site, no, name);
  if (badInputMsg) {
    const errResult = { ok: false, site: site.toUpperCase(), bidNo: no, query: no || name, errorCode: 'BAD_INPUT', error: badInputMsg };
    log(`실패: ${badInputMsg}`);
    process.stdout.write(JSON.stringify(errResult, null, 2) + '\n');
    process.exit(2);
  }

  let months;
  if (site === 'g2b') {
    months = Number(opt.months || 6);
    if (![1, 3, 6].includes(months)) usage('--months 는 1, 3, 6 중 하나');
  } else if (site === 'ex') {
    months = Number(opt.months || 12);
    if (!(months >= 1 && months <= 12)) usage('도로공사 --months 는 1~12');
  }

  let chromium;
  try {
    ({ chromium } = require('playwright'));
  } catch (e) {
    const msg = 'playwright 패키지가 없습니다. `npm install && npx playwright install chromium` 실행 후 다시 시도하세요.';
    log(`실패: ${msg}`);
    process.stdout.write(JSON.stringify({ ok: false, site: site.toUpperCase(), bidNo: no, query: no || name, errorCode: 'MISSING_DEP', error: msg }, null, 2) + '\n');
    process.exit(1);
  }

  const label = (no || name).replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 40);
  const stamp = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 19).replace(/[-:T]/g, '').replace(/^(\d{8})/, '$1_');
  const outDir = path.resolve(opt.out || path.join(__dirname, '..', '..', 'data', 'bid_result', `${site}_${label}_${stamp}`));
  fs.mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch();
  let result;
  let exitCode = 0;
  try {
    if (site === 'lh') {
      result = await fetchLH({ bidNum: no, degree: opt.degree || ordFromNo, bidName: name, withNotice, outDir, browser });
    } else if (site === 'g2b') {
      result = await fetchG2B({ bidNo: no, bidOrd: opt.ord || ordFromNo, bidName: name, months, withNotice, outDir, browser });
    } else {
      result = await fetchEX({ bidNo: no, bidName: name, months, withNotice, outDir, browser });
    }
    result.ok = true;
    result.fetchedAt = new Date().toISOString();
    result.outDir = outDir;
  } catch (e) {
    const code = e.code || 'ERROR';
    exitCode = ['BAD_INPUT', 'NOT_FOUND', 'AMBIGUOUS'].includes(code) ? 2 : ['FAILED_BID', 'NOT_PUBLIC', 'NOT_OPENED', 'SITE_ALERT'].includes(code) ? 3 : 1;
    result = { ok: false, site: site.toUpperCase(), bidNo: no, query: no || name, errorCode: code, error: String(e.message || e).split('\n')[0], outDir };
    if (Array.isArray(e.candidates)) result.candidates = e.candidates;
    log(`실패: ${result.error}`);
  } finally {
    await browser.close().catch(() => {});
  }

  const resultPath = path.join(outDir, 'result.json');
  fs.writeFileSync(resultPath, JSON.stringify(result, null, 2));
  if (result.ok) {
    const td = runAutoTradeDetection(resultPath);
    if (td) {
      result.tradeDetection = td;
      if (td.recommendedSubs && td.recommendedSubs.length) {
        log(`자동 공종 판별: ${td.recommendedSubs.join(', ')} (신뢰도: ${td.confidence})`);
      }
      fs.writeFileSync(resultPath, JSON.stringify(result, null, 2));
    }
    const notice = result.notice || {};
    if (Array.isArray(notice.attachments) && notice.attachments.length) {
      const ev = runEvalIndustry(resultPath);
      if (ev) {
        result.evalIndustry = ev;
        log(ev.ok ? `평가기준 업종(공고문): ${ev.industry || '(업종명 미추출 — 원문 확인)'}${ev.standardSubs && ev.standardSubs.length ? ` → ${ev.standardSubs.join(', ')}` : ''}${ev.division ? ` / 토건 업체는 ${ev.division}` : ''}` : '평가기준 업종: 공고문에서 찾지 못함');
        fs.writeFileSync(resultPath, JSON.stringify(result, null, 2));
      }
    }
    // 메일 첨부 목록(① 입찰공고 상세 PDF → ② 입찰공고문 → ③ 개찰결과 PDF)
    const mail = buildMailAttachments(result);
    result.mailAttachments = mail.attachments;
    result.mailAttachmentsSkipped = mail.skipped;
    result.mailAttachmentsBytes = mail.totalBytes;
    log(`메일 첨부 ${mail.attachments.length}건 (${(mail.totalBytes / 1048576).toFixed(1)}MB): ${mail.attachments.map(a => a.role).join(' → ')}`
      + (mail.skipped.length ? ` / 제외 ${mail.skipped.length}건: ${mail.skipped.map(x => `${x.name}(${x.reason})`).join(', ')}` : ''));
    fs.writeFileSync(resultPath, JSON.stringify(result, null, 2));
  }
  process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  process.exit(exitCode);
})();
