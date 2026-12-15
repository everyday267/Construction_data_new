#!/usr/bin/env node
// 시공능력평가 조회 HTML 화면 자동 캡처 (PDF + PNG)
// 로컬 `(<연도>) 건설업시공능력평가 조회_v5.html`을 Playwright Chromium으로 열어
// 개찰결과 기준금액(원/백만원)·업체명·공종을 자동 입력·검색한 뒤, 확인화면을 PDF(A4 가로)와 PNG로 저장한다.
// (100% 오프라인 동작 — 외부 네트워크 불필요)
//
// 사용법:
//   node scripts/bid_result/capture_capability_html.js --bid-json data/bid_result/.../result.json --company "삼성물산" --company "현대건설" --sub 토목건축
//   node scripts/bid_result/capture_capability_html.js --amount 150000000000 --company "현대건설" --sub 토목건축 --format both
//   node scripts/bid_result/capture_capability_html.js --amount-m 150000 --company "현대건설" --format pdf
//
// 옵션:
//   --bid-json <파일>     fetch_bid_result.js 결과 JSON (기준금액·공고명·도로공사 winner 자동 반영)
//   --company <업체명>    검색할 업체명 (최대 10개 반복 지정 가능. '업체명:60' 지분 표기도 자동 정리)
//   --sub <공종>          공종 필터 (최대 3개 반복 지정 가능. 부분 일치 자동 매칭, 예: 토목건축 → 토목건축공사업)
//   --auto-sub            상세공고·붙임파일·공고명에서 공종 자동 판별 (scripts/detect_trade.py 호출)
//   --notice-text <문구>  입찰공고 상세 화면 텍스트(업종제한 등) — 지정 시 자동 판별 활성
//   --notice-file <파일>  입찰공고 상세 텍스트/HTML 파일 — 지정 시 자동 판별 활성
//   --attachment <파일>   공고 붙임파일(PDF/HWPX/HWP/DOCX/TXT) — 지정 시 자동 판별 활성
//   --amount <원>         비교 기준금액 (원 단위)
//   --amount-m <백만원>   비교 기준금액 (백만원 단위)
//   --basis-label <이름>  기준금액 라벨 (기본: 추정금액/예정가격/기준금액)
//   --format <형식>       both(기본) | pdf | png
//   --html <파일>         조회기 HTML 경로 (미지정 시 루트의 최신 `(*) 건설업시공능력평가 조회_v5.html`)
//   --out <폴더>          출력 폴더 (기본: --bid-json 폴더, 없으면 data/bid_result/capability_<시각>/)
//   --exact-off           법인표기((주)/주식회사/공백) 무시 옵션 끄기
//
// 출력: stdout → 결과 JSON (files[]에 PDF/PNG 경로·sha256·mimeType 포함). 진행 로그는 stderr.
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { pathToFileURL } = require('url');
const { log, newContext, sha256, fileInfo, verifyPdfText } = require('./common');

const ROOT = path.resolve(__dirname, '..', '..');

function parseArgs(argv) {
  const opt = { company: [], sub: [], 'notice-text': [], 'notice-file': [], attachment: [] };
  const multi = new Set(['company', 'sub', 'notice-text', 'notice-file', 'attachment']);
  const flags = new Set(['exact-off', 'auto-sub']);
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith('--')) continue;
    const k = a.slice(2);
    if (flags.has(k)) {
      opt[k] = true;
      continue;
    }
    const v = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : '';
    if (multi.has(k)) {
      if (v.trim()) opt[k].push(v.trim());
    } else {
      opt[k] = v;
    }
  }
  return opt;
}

function stripShareSuffix(spec) {
  return String(spec || '').trim().replace(/:\d+(?:\.\d+)?%?$/, '').trim();
}

function findLatestHtml(rootDir = ROOT) {
  const files = fs.readdirSync(rootDir)
    .filter(f => /^\(\d{4}\)\s*건설업시공능력평가 조회_v\d+\.html$/.test(f))
    .sort()
    .reverse();
  if (!files.length) return null;
  return path.join(rootDir, files[0]);
}

function matchSubOptions(availableSubs, requestedSubs) {
  const norm = s => String(s || '').replace(/\s+/g, '').toLowerCase();
  const matched = [];
  const unmatched = [];
  for (const req of requestedSubs) {
    const nr = norm(req);
    const exact = availableSubs.find(s => norm(s) === nr);
    if (exact) {
      if (!matched.includes(exact)) matched.push(exact);
      continue;
    }
    const partials = availableSubs.filter(s => norm(s).includes(nr));
    if (partials.length) {
      for (const p of partials) {
        if (!matched.includes(p)) matched.push(p);
      }
    } else {
      unmatched.push(req);
    }
  }
  return { matched: matched.slice(0, 3), unmatched };
}

function runAutoTradeDetect(opt, rootDir = ROOT) {
  const args = [path.join(rootDir, 'scripts', 'detect_trade.py'), '--format', 'json'];
  if (opt['bid-json']) args.push('--bid-json', path.resolve(opt['bid-json']));
  for (const t of opt['notice-text'] || []) args.push('--notice-text', t);
  for (const f of opt['notice-file'] || []) args.push('--notice-file', path.resolve(f));
  for (const a of opt.attachment || []) args.push('--attachment', path.resolve(a));
  if (opt.title) args.push('--title', opt.title);
  const out = execFileSync('python3', args, { encoding: 'utf-8' });
  return JSON.parse(out);
}

function resolveOptions(opt, rootDir = ROOT) {
  const format = (opt.format || 'both').toLowerCase();
  if (!['both', 'pdf', 'png'].includes(format)) {
    return { error: `--format 은 both, pdf, png 중 하나여야 합니다: ${format}` };
  }

  const htmlFile = opt.html ? path.resolve(opt.html) : findLatestHtml(rootDir);
  if (!htmlFile || !fs.existsSync(htmlFile)) {
    return { error: `조회기 HTML 파일을 찾지 못했습니다: ${opt.html || '(루트 *_v5.html)'}` };
  }

  const rawCompanies = (opt.company || []).map(s => String(s || '').trim()).filter(Boolean);
  const companies = rawCompanies.map(stripShareSuffix).filter(Boolean);
  let subs = (opt.sub || []).map(s => s.trim()).filter(Boolean);
  let bid = null;
  let bidJsonDir = null;
  if (opt['bid-json']) {
    const bp = path.resolve(opt['bid-json']);
    if (!fs.existsSync(bp)) return { error: `개찰결과 JSON 파일이 없습니다: ${bp}` };
    bid = JSON.parse(fs.readFileSync(bp, 'utf-8'));
    if (!bid.ok) return { error: `실패한 개찰결과 JSON입니다: ${bid.error || 'unknown'}` };
    bidJsonDir = path.dirname(bp);
    if (!companies.length && bid.winner) {
      rawCompanies.push(String(bid.winner).trim());
      companies.push(stripShareSuffix(bid.winner));
    }
  }

  const contractTypeOpt = (opt['contract-type'] || 'auto').toLowerCase();
  if (!['auto', 'standalone', 'jv'].includes(contractTypeOpt)) {
    return { error: `--contract-type 은 auto, standalone, jv 중 하나여야 합니다: ${contractTypeOpt}` };
  }
  const hasShare = rawCompanies.some(s => /:\d+(?:\.\d+)?%?$/.test(s));
  const contractType = contractTypeOpt === 'auto'
    ? ((companies.length > 1 || hasShare) ? 'jv' : 'standalone')
    : contractTypeOpt;

  let tradeDetection = null;
  const shouldAuto = !!opt['auto-sub']
    || (opt['notice-text'] && opt['notice-text'].length > 0)
    || (opt['notice-file'] && opt['notice-file'].length > 0)
    || (opt.attachment && opt.attachment.length > 0);
  // 공고문의 평가기준 업종(fetch_bid_result.js 가 result.json 의 evalIndustry 에 기록)이 있으면 참가자격 후보보다 우선
  const evalIndustry = (bid && bid.evalIndustry && bid.evalIndustry.ok) ? bid.evalIndustry : null;
  if (!subs.length && shouldAuto && evalIndustry && Array.isArray(evalIndustry.lookupSubs) && evalIndustry.lookupSubs.length) {
    subs = evalIndustry.lookupSubs.slice(0, 3);
  }
  if (!subs.length && shouldAuto) {
    try {
      tradeDetection = runAutoTradeDetect(opt, rootDir);
      if (Array.isArray(tradeDetection.recommendedSubs) && tradeDetection.recommendedSubs.length) {
        subs = tradeDetection.recommendedSubs.slice(0, 3);
      }
    } catch (e) {
      return { error: `자동 공종 판별 실패: ${String(e.message || e).split('\n')[0]}` };
    }
  }

  if (!companies.length && !subs.length) {
    return { error: '--company 또는 --sub 중 하나 이상 지정해야 합니다 (또는 winner가 포함된 --bid-json 사용)' };
  }
  if (companies.length > 10) {
    return { error: `업체명은 최대 10개까지 지정할 수 있습니다 (현재 ${companies.length}개)` };
  }

  let basisWon = null;
  let basisLabel = opt['basis-label'] || '기준금액';
  let unit = 'W';
  if (bid && bid.basis && typeof bid.basis.amount === 'number') {
    basisWon = Math.round(bid.basis.amount);
    basisLabel = opt['basis-label'] || bid.basis.label || '기준금액';
    unit = 'W';
  }
  if (opt.amount !== undefined && opt.amount !== '') {
    const n = Number(String(opt.amount).replace(/[,\s원]/g, ''));
    if (!Number.isFinite(n) || n <= 0) return { error: `올바른 --amount 금액이 아닙니다: ${opt.amount}` };
    basisWon = Math.round(n);
    unit = 'W';
  } else if (opt['amount-m'] !== undefined && opt['amount-m'] !== '') {
    const n = Number(String(opt['amount-m']).replace(/[,\s]/g, ''));
    if (!Number.isFinite(n) || n <= 0) return { error: `올바른 --amount-m 금액이 아닙니다: ${opt['amount-m']}` };
    basisWon = Math.round(n * 1_000_000);
    unit = 'M';
  }

  const safeTag = s => String(s || '').replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 40);
  const labelBase = bid
    ? `${bid.site || 'BID'}_${bid.bidNo}${bid.bidOrd ? '-' + bid.bidOrd : ''}`
    : (companies[0] || subs[0]);
  const fileLabel = safeTag(labelBase);

  const stamp = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 19).replace(/[-:T]/g, '').replace(/^(\d{8})/, '$1_');
  const outDir = path.resolve(
    opt.out || bidJsonDir || path.join(rootDir, 'data', 'bid_result', `capability_${fileLabel}_${stamp}`)
  );

  return {
    format,
    htmlFile,
    companies,
    companySpecs: rawCompanies,
    contractType,
    subs,
    tradeDetection,
    evalIndustry: (!opt.sub || !opt.sub.length) ? evalIndustry : null,
    bid,
    basisWon,
    basisLabel,
    unit,
    exactOff: !!opt['exact-off'],
    fileLabel,
    outDir,
  };
}

function pngInfo(file, kind) {
  const abs = path.resolve(file);
  const st = fs.statSync(abs);
  const head = fs.readFileSync(abs).subarray(0, 8);
  const isPng = head[0] === 0x89 && head[1] === 0x50 && head[2] === 0x4e && head[3] === 0x47;
  if (!isPng || st.size < 2000) throw new Error(`PNG 파일이 정상 저장되지 않음: ${abs} (${st.size} bytes)`);
  return { kind, path: abs, name: path.basename(abs), mimeType: 'image/png', bytes: st.size, sha256: sha256(abs) };
}

async function captureHtml(cfg) {
  let chromium;
  try {
    ({ chromium } = require('playwright'));
  } catch (e) {
    const err = new Error('playwright 패키지가 없습니다. `npm install && npx playwright install chromium` 실행 후 다시 시도하세요.');
    err.code = 'MISSING_DEP';
    throw err;
  }

  fs.mkdirSync(cfg.outDir, { recursive: true });
  const browser = await chromium.launch();
  try {
    const ctx = await newContext(browser);
    const page = await ctx.newPage();
    log(`조회기 HTML 열기: ${path.basename(cfg.htmlFile)}`);
    await page.goto(pathToFileURL(cfg.htmlFile).href, { waitUntil: 'load', timeout: 60000 });
    await page.waitForFunction(() => Array.isArray(window._catSubs) && window._catSubs.length > 0, null, { timeout: 30000 });

    if (cfg.exactOff) {
      await page.uncheck('#normToggle');
    }

    // 업체명 입력
    for (let i = 0; i < cfg.companies.length; i++) {
      if (i > 0) await page.click('.btn-add');
      await page.locator('#nameWrap .name-input').nth(i).fill(cfg.companies[i]);
    }

    // 공종 필터 선택
    const availableSubs = await page.evaluate(() => window._catSubs || []);
    const { matched: selectedSubs, unmatched: unmatchedSubs } = matchSubOptions(availableSubs, cfg.subs);
    if (selectedSubs.length) {
      await page.click('#catSelectedBox');
      for (const s of selectedSubs) {
        await page.evaluate(val => {
          const cb = Array.from(document.querySelectorAll('#catDropdown input[type=checkbox]')).find(c => c.dataset.val === val);
          if (cb && !cb.checked) { cb.checked = true; onCatCheck(cb); }
        }, s);
      }
      await page.click('header h1'); // 드롭다운 닫기
    }

    // 기준금액 입력
    if (cfg.basisWon !== null) {
      await page.selectOption('#epUnit', cfg.unit);
      const displayVal = cfg.unit === 'M'
        ? Math.round(cfg.basisWon / 1_000_000).toLocaleString('en-US')
        : cfg.basisWon.toLocaleString('en-US');
      await page.fill('#epInput', displayVal);
    }

    // 공고 컨텍스트 배너 표시 (증빙 가독성)
    const bannerLines = [];
    if (cfg.bid) {
      const noStr = cfg.bid.bidOrd ? `${cfg.bid.bidNo}-${cfg.bid.bidOrd}` : cfg.bid.bidNo;
      bannerLines.push(`공고: ${cfg.bid.title || '-'} (${cfg.bid.siteName || cfg.bid.site} ${noStr})`);
    }
    if (cfg.companies.length) {
      const typeLabel = cfg.contractType === 'jv' ? '공동수급(JV)' : '단독이행';
      const formattedMembers = (cfg.companySpecs || cfg.companies).map(s => {
        const m = String(s).match(/^(.*?):(\d+(?:\.\d+)?)%?$/);
        return m ? `${m[1].trim()}(${m[2]}%)` : s;
      });
      bannerLines.push(`이행방식: ${typeLabel} (${cfg.companies.length}개사: ${formattedMembers.join(', ')})`);
    }
    if (cfg.basisWon !== null) {
      bannerLines.push(
        `비교 기준 (${cfg.basisLabel}): ${cfg.basisWon.toLocaleString('ko-KR')}원 (${Math.round(cfg.basisWon / 1_000_000).toLocaleString('ko-KR')} 백만원)`
      );
    }
    if (cfg.evalIndustry) {
      const ev = cfg.evalIndustry;
      bannerLines.push(`평가기준 업종 (공고문): ${(ev.standardSubs || []).join(', ') || ev.industry}`
        + (ev.division ? ` — 토목건축공사업 업체는 ${ev.division} 평가액 기준 (조회기 값은 토건 전체 평가액)` : ''));
    }
    if (cfg.tradeDetection && cfg.tradeDetection.trades && cfg.tradeDetection.trades.length) {
      const desc = cfg.tradeDetection.trades
        .slice(0, 3)
        .map(t => `${t.sub} [${t.sourceLabel}${t.file ? ' · ' + t.file : ''}]`)
        .join(', ');
      bannerLines.push(`적용 공종 (자동 판별): ${desc}`);
    }
    if (bannerLines.length) {
      await page.evaluate(lines => window.setContextBanner && window.setContextBanner(lines), bannerLines);
    }

    // 검색 실행 및 완료 대기
    await page.click('.btn-primary');
    await page.waitForFunction(
      () => {
        const txt = (document.getElementById('statusText') || document.getElementById('statusBar')).innerText || '';
        return txt.includes('검색 결과:');
      },
      null,
      { timeout: 30000 }
    );

    const summary = await page.evaluate(() => {
      // 결과가 500건 이하이면 전체 표시 (최대 500건까지 캡처)
      const count = typeof filtered !== 'undefined' && Array.isArray(filtered) ? filtered.length : 0;
      const statusText = (document.getElementById('statusText') || document.getElementById('statusBar')).innerText.trim();
      const firstRowName = document.querySelector('#tbody tr td:nth-child(4)')?.innerText?.trim() || null;
      return { count, statusText, firstRowName };
    });
    log(`검색 완료: ${summary.statusText}`);

    const files = [];
    if (cfg.format === 'pdf' || cfg.format === 'both') {
      const pdfPath = path.join(cfg.outDir, `시공능력확인_${cfg.fileLabel}.pdf`);
      await page.pdf({ path: pdfPath, format: 'A4', landscape: true, printBackground: true });
      const info = fileInfo(pdfPath, '시공능력확인화면(PDF)');
      info.mimeType = 'application/pdf';
      const checks = [];
      if (cfg.bid && cfg.bid.bidNo) checks.push(cfg.bid.bidNo);
      if (cfg.basisWon !== null) checks.push(Math.round(cfg.basisWon / 1_000_000).toLocaleString('en-US'));
      if (checks.length) info.textCheck = verifyPdfText(pdfPath, checks);
      files.push(info);
      log(`PDF 저장: ${pdfPath} (${info.bytes} bytes)`);
    }

    if (cfg.format === 'png' || cfg.format === 'both') {
      // PNG 캡처 시 스크롤 잘림·제외 버튼 숨김 처리
      await page.evaluate(() => {
        const wrap = document.querySelector('.tbl-wrap');
        if (wrap) { wrap.style.maxHeight = 'none'; wrap.style.overflow = 'visible'; }
        document.querySelectorAll('.col-del').forEach(el => { el.style.display = 'none'; });
        const pm = document.getElementById('printMeta');
        if (pm) pm.style.display = 'inline';
      });
      await page.waitForTimeout(200);
      const pngPath = path.join(cfg.outDir, `시공능력확인_${cfg.fileLabel}.png`);
      await page.screenshot({ path: pngPath, fullPage: true });
      const info = pngInfo(pngPath, '시공능력확인화면(PNG)');
      files.push(info);
      log(`PNG 저장: ${pngPath} (${info.bytes} bytes)`);
    }

    const result = {
      ok: true,
      htmlFile: cfg.htmlFile,
      contractType: cfg.contractType,
      companies: cfg.companies,
      selectedSubs,
      unmatchedSubs,
      tradeDetection: cfg.tradeDetection,
      basis: cfg.basisWon !== null
        ? { label: cfg.basisLabel, amount: cfg.basisWon, amountMillion: Math.round(cfg.basisWon / 1_000_000) }
        : null,
      resultCount: summary.count,
      statusText: summary.statusText,
      capturedAt: new Date().toISOString(),
      outDir: cfg.outDir,
      files,
    };
    fs.writeFileSync(path.join(cfg.outDir, 'capability_capture.json'), JSON.stringify(result, null, 2));
    return result;
  } finally {
    await browser.close().catch(() => {});
  }
}

if (require.main === module) {
  (async () => {
    const opt = parseArgs(process.argv.slice(2));
    const cfg = resolveOptions(opt);
    if (cfg.error) {
      const errOut = { ok: false, errorCode: 'BAD_INPUT', error: cfg.error };
      log(`실패: ${cfg.error}`);
      process.stdout.write(JSON.stringify(errOut, null, 2) + '\n');
      process.exit(2);
    }
    try {
      const result = await captureHtml(cfg);
      process.stdout.write(JSON.stringify(result, null, 2) + '\n');
      process.exit(0);
    } catch (e) {
      const errOut = { ok: false, errorCode: e.code || 'ERROR', error: String(e.message || e).split('\n')[0] };
      log(`실패: ${errOut.error}`);
      process.stdout.write(JSON.stringify(errOut, null, 2) + '\n');
      process.exit(1);
    }
  })();
}

module.exports = { parseArgs, stripShareSuffix, findLatestHtml, matchSubOptions, resolveOptions };
