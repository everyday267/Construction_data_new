// 나라장터(www.g2b.go.kr) 개찰결과 수집
// 사람이 하는 순서 그대로: 입찰 > 입찰개찰/낙찰 > 개찰결과분류조회 → 공고번호 검색 → [개찰완료]
//   → 개찰결과 화면 [인쇄하기]  → PDF ①
//   → 복수예비가격 및 예정가격 [보기] → 예비가격산정결과 팝업 [인쇄하기] → PDF ② (예정가격 증빙)
// 나라장터 [인쇄하기]는 브라우저 인쇄창(window.print)을 여는 방식이라, 크롬 "PDF로 저장"과 같은
// 결과를 헤드리스 크롬의 page.pdf()로 만든다.
const fs = require('fs');
const path = require('path');
const {
  log, newContext, toWon, readFieldsInPage, verifyPdfText, fileInfo, withRetry, fatal, todaySlash,
  sanitizeFilename, attachmentInfo, selectNoticeAttachments,
} = require('./common');

const HOME = 'https://www.g2b.go.kr/';
const SEL = {
  gnbBid: '#mf_wfm_gnb_wfm_gnbMenu_genDepth1_1_btn_menuLvl1',              // 상단 메뉴 [입찰]
  menuNoticeList: '#mf_wfm_gnb_wfm_gnbMenu_genDepth1_1_genDepth2_0_genDepth3_0_btn_menuLvl3_span', // 입찰공고목록
  menuOpeningResult: '#mf_wfm_gnb_wfm_gnbMenu_genDepth1_1_genDepth2_4_genDepth3_0_btn_menuLvl3_span', // 개찰결과분류조회
  bidNoInput: '#mf_wfm_container_ibxBidPbancNo',
  bidNameInput: '#mf_wfm_container input[title="공고명"]',
  searchBtn: '#mf_wfm_container_btnS0001',
  printBtn: '#mf_wfm_cntsHeader_btnPrint',
  rsveViewBtn: '#mf_wfm_container_godsBtnRsvePrce',                        // 복수예비가격 및 예정가격 [보기]
  rsvePopup: '#mf_wfm_container_RsvePrceCmpuRsltPL',                       // 예비가격산정결과 팝업
  rsvePrintBtn: '#mf_wfm_container_RsvePrceCmpuRsltPL_wframe_popupCntsHeader_btnPrint',
  noticeBidNoInput: '#mf_wfm_container_tacBidPbancLst_contents_tab2_body_ibxBidPbancNo',
  noticeExcludeClosedChk: '#mf_wfm_container_tacBidPbancLst_contents_tab2_body_chkSlprRcptDdlnYn_input_0',
  noticeSearchBtn: '#mf_wfm_container_tacBidPbancLst_contents_tab2_body_btnS0004',
};
const MAIN_KEYS = ['입찰공고번호', '참조번호', '실제개찰일시', '입찰공고명', '공고기관', '수요기관', '공사예정금액(추정금액)'];
const RSVE_KEYS = ['입찰공고번호', '입찰분류', '재입찰번호', '입찰공고명', '참조번호', '계약법구분', '실제개찰일시', '예정가격', '기초금액'];
const NOTICE_KEYS = ['업종제한', '업종제한사항', '주공종', '허용업종', '투찰가능업종', '공동수급협정서제출및구성방식', '공동수급협정서접수여부', '공동계약여부'];

// 좌표 클릭 대신 요소에 click 이벤트 (나라장터는 레이아웃이 늦게 잡혀 다른 요소가 버튼을 가리는 일이 잦음)
async function jsClick(page, selector, timeout = 60000) {
  await page.waitForSelector(selector, { state: 'attached', timeout });
  await page.$eval(selector, el => el.click());
}

// 로딩바가 사라지길 기다린 뒤, 보이는 공지 팝업(w2window)을 모두 닫는다. keep: 닫지 않을 팝업 id
async function closePopups(page, keep = []) {
  let quiet = 0;
  for (let k = 0; k < 30 && quiet < 2; k++) {
    await page.waitForFunction(() => !Array.from(document.querySelectorAll('[id^="___processbar"]')).some(e => e.offsetParent !== null), null, { timeout: 60000 }).catch(() => {});
    const n = await page.evaluate(keep => {
      const ds = Array.from(document.querySelectorAll('div.w2window[role=dialog]')).filter(d => d.offsetParent !== null && !keep.includes(d.id));
      if (!ds.length) return 0;
      const d = ds[ds.length - 1];
      const c = d.querySelector('[id$="_close"], .w2window_close');
      if (c) c.click(); else d.style.display = 'none';
      return ds.length;
    }, keep);
    if (n === 0) { quiet++; await page.waitForTimeout(1500); } else { quiet = 0; await page.waitForTimeout(700); }
  }
}

async function openHome(page) {
  for (let attempt = 1; attempt <= 4; attempt++) {
    try {
      await page.goto(HOME, { timeout: 60000, waitUntil: 'domcontentloaded' });
    } catch (e) {
      log(`나라장터 접속 실패 (${attempt}/4): ${e.message.split('\n')[0]}`);
      continue;
    }
    const t0 = Date.now();
    while (Date.now() - t0 < 100000) {
      const ok = await page.evaluate(sel => document.styleSheets.length >= 8 && !!document.querySelector(sel), SEL.gnbBid).catch(() => false);
      if (ok) {
        await page.waitForTimeout(5000);
        await closePopups(page);
        return;
      }
      await page.waitForTimeout(2000);
    }
    log(`나라장터 첫 화면 로딩 지연, 다시 접속 (${attempt}/4)`);
  }
  throw new Error('나라장터 첫 화면을 열지 못했습니다');
}

// 개찰일자 기간 라디오(1개월/3개월/6개월) 선택 후 시작일 확인
async function clickPeriod(page, months) {
  const label = `${months}개월`;
  const ok = await page.evaluate(label => {
    const l = Array.from(document.querySelectorAll('label.w2radio_label'))
      .find(e => e.offsetParent !== null && (e.innerText || '').trim() === label);
    if (l) l.click();
    return !!l;
  }, label);
  await page.waitForTimeout(800);
  const from = await page.evaluate(() => {
    const i = Array.from(document.querySelectorAll('input[id$="ibxStrDay"]')).find(e => e.offsetParent !== null);
    return i ? i.value : null;
  });
  if (!ok) log(`개찰일자 [${label}] 선택 항목을 찾지 못해 기본 기간(1개월)으로 검색`);
  else log(`개찰일자 기간: ${label} (시작일 ${from})`);
}

// 공고명 비교용: 공백 제거
const normName = s => (s || '').replace(/\s+/g, '');

// 나라장터 입찰공고목록 → 공고상세 화면 PDF + 업종제한 텍스트 + 공고문/입찰안내서 붙임파일 수집
async function collectG2bNotice(page, { bidNo, bidOrd, outDir }) {
  const ordTag = bidOrd || '000';
  log(`나라장터 입찰공고 상세 조회: ${bidNo}-${ordTag}`);
  await closePopups(page);

  // 이미 열린 세션에서 입찰 > 입찰공고목록 이동 (SSO 재로딩 생략)
  await jsClick(page, SEL.gnbBid);
  await page.waitForTimeout(1500);
  await jsClick(page, SEL.menuNoticeList);
  await page.waitForSelector(SEL.noticeBidNoInput, { state: 'visible', timeout: 60000 });
  await closePopups(page);
  await page.waitForTimeout(1200);

  // 공고일 기간은 넉넉하게 '최근6개월' 선택 (개찰일보다 공고일이 앞설 수 있음)
  await page.evaluate(() => {
    const labels = Array.from(document.querySelectorAll('label.w2radio_label')).filter(e => e.offsetParent !== null);
    const l = labels.find(e => (e.innerText || '').trim() === '최근6개월')
      || labels.find(e => (e.innerText || '').trim() === '6개월');
    if (l) l.click();
  });
  await page.waitForTimeout(600);

  // '입찰마감제외' 체크박스가 기본 체크되어 있으므로 해제해야 이미 개찰된 공고가 검색됨
  const chk = await page.$(SEL.noticeExcludeClosedChk);
  if (chk) {
    const checked = await chk.isChecked().catch(() => false);
    if (checked) {
      await chk.click({ force: true }).catch(() => page.$eval(SEL.noticeExcludeClosedChk, el => el.click()));
      await page.waitForTimeout(400);
    }
  }

  await page.fill(SEL.noticeBidNoInput, bidNo);
  await page.$eval(SEL.noticeBidNoInput, el => {
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.blur();
  });
  await jsClick(page, SEL.noticeSearchBtn);

  const waitNoticeRow = async () => {
    const t0 = Date.now();
    while (Date.now() - t0 < 45000) {
      await page.waitForTimeout(1500);
      const st = await page.evaluate(no => {
        const busy = Array.from(document.querySelectorAll('[id^="___processbar"]')).some(e => e.offsetParent !== null);
        if (busy) return 'busy';
        const rows = Array.from(document.querySelectorAll('#mf_wfm_container tbody tr')).filter(r => r.offsetParent !== null);
        if (rows.some(r => (r.innerText || '').includes(no))) return 'found';
        const c = document.getElementById('mf_wfm_container');
        if (c && /데이터가 없/.test(c.innerText)) return 'empty';
        return 'wait';
      }, bidNo).catch(() => 'wait');
      if (st === 'found') return 'found';
      if (st === 'empty' && Date.now() - t0 > 8000) return 'empty';
    }
    return 'timeout';
  };

  let st = await waitNoticeRow();
  if (st === 'empty') {
    // 6개월 이전 공고일 가능성: 시작일 입력칸을 1년 전으로 확장 후 1회 재검색
    const widened = await page.evaluate(fromYmd => {
      const inp = Array.from(document.querySelectorAll('#mf_wfm_container input')).find(
        i => i.offsetParent !== null && /StrDay|StrDt|FromDt/i.test(i.id || '') && /^\d{4}[/-]\d{2}[/-]\d{2}$/.test((i.value || '').trim())
      );
      if (!inp) return false;
      inp.value = inp.value.includes('-') ? fromYmd.replace(/\//g, '-') : fromYmd;
      inp.dispatchEvent(new Event('change', { bubbles: true }));
      inp.blur();
      return true;
    }, todaySlash(-365));
    if (widened) {
      log('공고일자 시작일을 최근 1년으로 확장해 재검색');
      await jsClick(page, SEL.noticeSearchBtn);
      st = await waitNoticeRow();
    }
  }
  if (st !== 'found') {
    return { ok: false, error: `나라장터 입찰공고목록에서 ${bidNo}을(를) 찾지 못했습니다 (${st})` };
  }
  await page.waitForTimeout(800);

  // 대상 행의 공고명 링크 클릭 → 입찰공고 상세 화면
  const clickedTitle = await page.evaluate(({ bidNo, fullNo }) => {
    const rows = Array.from(document.querySelectorAll('#mf_wfm_container tbody tr'))
      .filter(r => r.offsetParent !== null && (r.innerText || '').includes(bidNo));
    const tr = rows.find(r => fullNo && (r.innerText || '').includes(fullNo)) || rows[0];
    if (!tr) return false;
    const links = Array.from(tr.querySelectorAll('a')).filter(a => a.offsetParent !== null && (a.innerText || '').trim().length > 0);
    // 공고번호 링크보다 공고명(텍스트가 가장 긴 <a>)을 우선 클릭
    const targetLink = links.sort((a, b) => (b.innerText || '').trim().length - (a.innerText || '').trim().length)[0];
    if (!targetLink) return false;
    targetLink.click();
    return true;
  }, { bidNo, fullNo: bidOrd ? `${bidNo}-${bidOrd}` : null });
  if (!clickedTitle) {
    return { ok: false, error: `나라장터 입찰공고목록에서 ${bidNo} 상세 링크를 찾지 못했습니다` };
  }

  // 상세 화면 로딩 대기
  const t1 = Date.now();
  let detailReady = false;
  while (Date.now() - t1 < 45000) {
    await page.waitForTimeout(1500);
    detailReady = await page.evaluate(no => {
      const busy = Array.from(document.querySelectorAll('[id^="___processbar"]')).some(e => e.offsetParent !== null);
      if (busy) return false;
      const root = document.getElementById('mf_wfm_container');
      if (!root) return false;
      const txt = root.innerText || '';
      if (!txt.includes(no)) return false;
      const hasTh = Array.from(root.querySelectorAll('th')).some(
        th => th.offsetParent !== null && /업종제한|입찰공고명|공사현장|공고서/.test((th.innerText || '').replace(/\s+/g, ''))
      );
      const hasFileTable = Array.from(root.querySelectorAll('table')).some(
        t => t.offsetParent !== null && /파일명/.test(t.innerText || '') && /파일크기/.test(t.innerText || '')
      );
      return hasTh || hasFileTable;
    }, bidNo).catch(() => false);
    if (detailReady) break;
  }
  await page.waitForTimeout(2000);
  await closePopups(page);
  if (!detailReady) {
    return { ok: false, error: `나라장터 입찰공고 상세 화면(${bidNo})이 열리지 않았습니다` };
  }

  // 업종제한·주공종·공동수급방식 추출
  const noticeFields = await page.evaluate(readFieldsInPage, { selector: '#mf_wfm_container', keys: NOTICE_KEYS });
  const extraLicenseText = await page.evaluate(() => {
    const tables = Array.from(document.querySelectorAll('#mf_wfm_container table'))
      .filter(t => t.offsetParent !== null)
      .map(t => (t.innerText || '').replace(/\s+/g, ' ').trim())
      .filter(txt => /(?:업종제한|투찰가능업종|허용업종)/.test(txt) && /공사업|업종/.test(txt) && txt.length < 2000);
    return tables.sort((a, b) => a.length - b.length)[0] || null;
  });

  const licenseParts = [];
  for (const k of ['업종제한사항', '주공종', '허용업종', '투찰가능업종', '업종제한']) {
    if (noticeFields[k]) licenseParts.push(`${k}: ${noticeFields[k]}`);
  }
  if (extraLicenseText && !licenseParts.some(p => p.includes(extraLicenseText.slice(0, 30)))) {
    licenseParts.push(extraLicenseText);
  }
  const licenseText = licenseParts.length ? licenseParts.join(' / ') : null;
  const jointVentureMethod = noticeFields['공동수급협정서제출및구성방식']
    || noticeFields['공동수급협정서접수여부']
    || noticeFields['공동계약여부']
    || null;

  // ① 입찰공고 상세 화면 PDF
  const noticePdfPath = path.join(outDir, `나라장터_${bidNo}-${ordTag}_입찰공고상세.pdf`);
  await page.pdf({ path: noticePdfPath, format: 'A4', printBackground: true });
  const noticePdf = fileInfo(noticePdfPath, '입찰공고상세');
  log(`입찰공고 상세 PDF 저장: ${noticePdfPath} (${noticePdf.bytes} bytes)`);

  // ② 공고 첨부파일 목록 수집 → 공고문 / 입찰안내서 위주 선별 다운로드
  const fileRows = await page.evaluate(() => {
    const out = [];
    const tables = Array.from(document.querySelectorAll('#mf_wfm_container table'))
      .filter(t => t.offsetParent !== null && /파일명/.test(t.innerText || '') && /파일크기/.test(t.innerText || ''));
    const allDownBtns = Array.from(document.querySelectorAll('#mf_wfm_container button[id$="_btnFileDown"], #mf_wfm_container input[type="button"][id$="_btnFileDown"]'))
      .filter(b => b.offsetParent !== null && b.id);

    for (const tbl of tables) {
      // 이 테이블과 가장 가까운 다운로드 버튼 찾기
      let downBtnId = null;
      let cur = tbl.parentElement;
      while (cur && cur.id !== 'mf_wfm_container') {
        const b = Array.from(cur.querySelectorAll('button[id$="_btnFileDown"], input[type="button"][id$="_btnFileDown"]'))
          .find(el => el.offsetParent !== null && el.id);
        if (b) { downBtnId = b.id; break; }
        cur = cur.parentElement;
      }
      if (!downBtnId && allDownBtns.length) downBtnId = allDownBtns[0].id;

      const trs = Array.from(tbl.querySelectorAll('tbody tr')).filter(tr => tr.offsetParent !== null);
      for (const tr of trs) {
        const cb = tr.querySelector('input[type="checkbox"][id*="___checkbox_CHK_"]');
        if (!cb || !cb.id) continue;
        const sel = tr.querySelector('select');
        const docType = sel && sel.selectedIndex >= 0 ? (sel.options[sel.selectedIndex].text || '').trim() : '';
        const tds = Array.from(tr.querySelectorAll('td')).filter(td => !td.querySelector('select'));
        const texts = tds.map(td => (td.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean);
        const name = texts.find(t => /\.[a-z0-9]{2,5}$/i.test(t) && t.length > 3) || '';
        const size = texts.find(t => /^[\d,.]+\s*(B|KB|MB|GB)$/i.test(t)) || '';
        if (name) out.push({ cbId: cb.id, downBtnId, docType, name, size });
      }
    }
    return out;
  });

  const { selected, skipped } = selectNoticeAttachments(fileRows);
  const attachments = [];
  let totalBytes = 0;
  const MAX_TOTAL = 15 * 1024 * 1024;

  const uncheckAllFileBoxes = async () => {
    await page.evaluate(() => {
      document.querySelectorAll('input[type="checkbox"][id*="___checkbox_CHK_"]').forEach(cb => {
        if (cb.offsetParent !== null && cb.checked) cb.click();
      });
    });
  };

  for (const f of selected) {
    try {
      if (!f.downBtnId) throw new Error('첨부파일 다운로드 버튼(_btnFileDown)을 찾지 못했습니다');
      await uncheckAllFileBoxes();
      await page.evaluate(id => {
        const cb = document.getElementById(id);
        if (cb && !cb.checked) cb.click();
      }, f.cbId);
      await page.waitForTimeout(400);

      const [dl] = await Promise.all([
        page.waitForEvent('download', { timeout: 60000 }),
        page.evaluate(btnId => {
          const btn = document.getElementById(btnId);
          if (btn) btn.click();
        }, f.downBtnId),
      ]);
      const origName = sanitizeFilename(f.name || dl.suggestedFilename(), `notice_${attachments.length}.bin`);
      const savePath = path.join(outDir, `나라장터_${bidNo}-${ordTag}_붙임_${origName}`);
      await dl.saveAs(savePath);
      const stFile = fs.statSync(savePath);
      if (stFile.size > 10 * 1024 * 1024 || totalBytes + stFile.size > MAX_TOTAL) {
        fs.unlinkSync(savePath);
        skipped.push({ name: f.name, reason: `다운로드 용량 초과 (${(stFile.size / 1024 / 1024).toFixed(1)}MB)` });
      } else {
        totalBytes += stFile.size;
        const ainfo = attachmentInfo(savePath, '입찰공고문');
        attachments.push(ainfo);
        log(`입찰공고 붙임파일 저장: ${savePath} (${ainfo.bytes} bytes)`);
      }
      await uncheckAllFileBoxes();
      await page.waitForTimeout(400);
    } catch (e) {
      skipped.push({ name: f.name, reason: `다운로드 실패: ${String(e.message || e).split('\n')[0]}` });
    }
  }

  return {
    ok: true,
    sourceUrl: page.url(),
    licenseText,
    jointVentureMethod,
    noticePdf,
    attachments,
    skippedAttachments: skipped,
  };
}

async function fetchG2B({ bidNo, bidOrd, bidName, months = 6, withNotice = true, outDir, browser }) {
  if (!bidNo && !bidName) throw fatal('공고번호나 공고명 중 하나는 있어야 합니다', 'BAD_INPUT');
  if (bidNo && !/^R\d{2}[A-Z]{2}\d{8}$/.test(bidNo)) throw fatal(`나라장터 입찰공고번호 형식이 아닙니다 (예: R26BK01883284): ${bidNo}`, 'BAD_INPUT');
  const query = bidNo || bidName;
  const givenNo = bidNo; // 공고명 검색이면 null — 시도마다 이 값에서 다시 시작
  return withRetry('나라장터 개찰결과', 3, async attempt => {
    bidNo = givenNo;
    const ctx = await newContext(browser);
    // 인쇄창 대신 PDF로 저장하기 위해 print/close 를 가로챈다 (팝업 인쇄용 새 창 포함)
    await ctx.addInitScript(() => {
      window.__printCalled = 0;
      window.print = function () { window.__printCalled++; };
      window.close = function () { window.__closeCalled = (window.__closeCalled || 0) + 1; };
    });
    let page;
    try {
      page = await ctx.newPage();
      log('나라장터 접속 (첫 화면 로딩에 30초~1분 걸림)');
      await openHome(page);

      log('입찰 > 입찰개찰/낙찰 > 개찰결과분류조회');
      await jsClick(page, SEL.gnbBid);
      await page.waitForTimeout(1500);
      await jsClick(page, SEL.menuOpeningResult);
      await page.waitForSelector(SEL.bidNoInput, { timeout: 60000 });
      await closePopups(page);
      await page.waitForTimeout(1500);
      await clickPeriod(page, months);
      const inputSel = bidNo ? SEL.bidNoInput : SEL.bidNameInput;
      await page.fill(inputSel, query);
      await page.$eval(inputSel, el => { el.dispatchEvent(new Event('change', { bubbles: true })); el.blur(); });
      const typed = await page.inputValue(inputSel);
      if (typed !== query) throw new Error(`${bidNo ? '공고번호' : '공고명'} 입력 실패 (입력칸 값: ${typed})`);
      log(`${bidNo ? '공고번호로' : '공고명으로'} 검색: ${query}`);
      await jsClick(page, SEL.searchBtn);

      // 검색 직후엔 이전(빈) 목록의 "데이터가 없음"이 잠시 남아 있으므로, 없음 판정은 8초 이상 지난 뒤에만 한다
      let found = 'timeout';
      const t0 = Date.now();
      while (Date.now() - t0 < 60000) {
        await page.waitForTimeout(1500);
        const st = await page.evaluate(key => {
          const busy = Array.from(document.querySelectorAll('[id^="___processbar"]')).some(e => e.offsetParent !== null);
          if (busy) return 'busy';
          const rows = Array.from(document.querySelectorAll('#mf_wfm_container tbody tr')).filter(r => r.offsetParent !== null);
          if (rows.some(r => r.innerText.replace(/\s+/g, '').includes(key))) return 'found';
          if (/데이터가 없/.test(document.getElementById('mf_wfm_container').innerText)) return 'empty';
          return 'wait';
        }, normName(query)).catch(() => 'wait');
        if (st === 'found') { found = st; break; }
        if (st === 'empty' && Date.now() - t0 > 8000) { found = st; break; }
      }
      if (found !== 'found') {
        if (found === 'empty') throw fatal(`나라장터 개찰결과에 '${query}'이(가) 없습니다 (최근 ${months}개월 개찰분, 실공고 기준). 개찰 전이거나 기간 밖일 수 있습니다.`, 'NOT_FOUND');
        throw new Error('검색 결과 대기 시간 초과');
      }
      await page.waitForTimeout(1000);

      // 검색 결과 행 전체 (셀 단위)
      const allRows = await page.evaluate(() => Array.from(document.querySelectorAll('#mf_wfm_container tbody tr'))
        .filter(r => r.offsetParent !== null && /R\d{2}[A-Z]{2}\d{8}-\d{3}/.test(r.innerText))
        .map(r => ({
          text: r.innerText.replace(/\s+/g, ' ').trim(),
          no: (r.innerText.match(/R\d{2}[A-Z]{2}\d{8}-\d{3}/) || [])[0],
          cells: Array.from(r.querySelectorAll('td')).map(td => td.innerText.replace(/\s+/g, ' ').trim()).filter(Boolean),
          button: (Array.from(r.querySelectorAll('button')).map(b => b.innerText.trim()).filter(Boolean)[0]) || null,
        })));
      let nameCandidates = [];
      if (!bidNo) {
        // 공고명 검색: 정확히 같은 공고명 우선, 서로 다른 공고번호가 둘 이상이면 고르지 않고 중단
        const matches = allRows.filter(r => normName(r.text).includes(normName(bidName)));
        const exact = matches.filter(r => r.cells.some(c => normName(c) === normName(bidName)));
        const pool = exact.length ? exact : matches;
        nameCandidates = matches.map(r => r.text);
        const numbers = [...new Set(pool.map(r => r.no.split('-')[0]))];
        if (!numbers.length) throw fatal(`공고명 '${bidName}'과(와) 맞는 행이 없습니다. 검색된 행: ${allRows.map(r => r.text).join(' / ') || '없음'}`, 'NOT_FOUND');
        if (numbers.length > 1) {
          throw fatal(
            `공고명 '${bidName}'에 해당하는 공고가 ${numbers.length}건입니다. 공고번호를 지정하세요: ${pool.map(r => r.text).join(' / ')}`,
            'AMBIGUOUS',
            { candidates: pool.map(r => ({ bidNo: r.no.split('-')[0], fullNo: r.no, text: r.text })) }
          );
        }
        bidNo = numbers[0];
        log(`공고명 → 공고번호 ${bidNo}${exact.length ? ' (공고명 정확히 일치)' : ' (공고명 부분 일치)'}`);
      }
      const rows = allRows.filter(r => r.no.startsWith(bidNo + '-')).map((r, i) => ({ i, ...r }));
      let candidates = rows;
      if (bidOrd) candidates = rows.filter(r => r.no === `${bidNo}-${bidOrd}`);
      if (!candidates.length) throw fatal(`${bidNo}-${bidOrd} 행이 없습니다. 검색된 행: ${rows.map(r => r.no).join(', ')}`, 'NOT_FOUND');
      const target = candidates.find(r => r.button === '개찰완료') || candidates[0];
      if (target.button !== '개찰완료') throw fatal(`개찰결과를 열 수 없습니다. 진행상태: ${target.text}`, 'NOT_OPENED');
      log(`대상: ${target.text}`);

      // [개찰완료] 클릭 → 개찰결과 화면. 클릭이 씹히는 경우가 있어 40초 안에 안 열리면 다시 누른다.
      let main = {};
      let shownNo = '';
      for (let c = 1; c <= 3 && !shownNo.startsWith(bidNo); c++) {
        await closePopups(page);
        const clicked = await page.evaluate(no => {
          const tr = Array.from(document.querySelectorAll('#mf_wfm_container tbody tr')).find(r => r.offsetParent !== null && r.innerText.includes(no));
          const b = tr && Array.from(tr.querySelectorAll('button')).find(b => b.innerText.trim() === '개찰완료');
          if (b) b.click();
          return !!b;
        }, target.no);
        if (!clicked && c === 1) throw new Error('개찰완료 버튼 클릭 실패');
        // 내용 기준 대기: 개찰결과 화면의 입찰공고번호 칸에 요청 번호가 찍히고 [보기] 버튼이 생길 때까지
        const t0 = Date.now();
        while (Date.now() - t0 < 40000) {
          await page.waitForTimeout(2000);
          const hasView = await page.$(SEL.rsveViewBtn).then(h => !!h).catch(() => false);
          if (!hasView) continue;
          main = await page.evaluate(readFieldsInPage, { selector: '#mf_wfm_container', keys: MAIN_KEYS }).catch(() => ({}));
          shownNo = (main['입찰공고번호'] || '').replace(/\s/g, '');
          if (shownNo.startsWith(bidNo)) break;
        }
        if (!shownNo.startsWith(bidNo)) log(`개찰결과 화면이 열리지 않아 [개찰완료] 다시 클릭 (${c}/3)`);
      }
      await page.waitForTimeout(2000);
      await closePopups(page);
      if (!shownNo.startsWith(bidNo)) throw new Error(`개찰결과 화면 공고번호 불일치: 요청 ${bidNo}, 화면 ${main['입찰공고번호']}`);
      const ord = (shownNo.match(/-(\d{3})/) || [])[1] || bidOrd || null;
      log(`개찰결과 화면 확인: ${main['입찰공고명']} (${shownNo})`);

      // PDF ① 개찰결과 화면 [인쇄하기]
      await jsClick(page, SEL.printBtn);
      await page.waitForTimeout(2500);
      const resultPdf = path.join(outDir, `나라장터_${bidNo}-${ord}_개찰결과.pdf`);
      await page.pdf({ path: resultPdf, format: 'A4', printBackground: true });

      // 예비가격산정결과 팝업 (예정가격)
      await jsClick(page, SEL.rsveViewBtn);
      await page.waitForSelector(SEL.rsvePopup, { state: 'attached', timeout: 60000 });
      let rsve = {};
      for (let i = 0; i < 45; i++) {
        rsve = await page.evaluate(readFieldsInPage, { selector: SEL.rsvePopup, keys: RSVE_KEYS });
        if (/\d/.test(rsve['예정가격'] || '')) break;
        await page.waitForTimeout(2000);
      }
      const rsveNo = (rsve['입찰공고번호'] || '').replace(/\s/g, '');
      if (!rsveNo.startsWith(bidNo)) throw new Error(`예정가격 팝업 공고번호 불일치: 요청 ${bidNo}, 팝업 ${rsve['입찰공고번호']}`);
      const plannedPrice = toWon(rsve['예정가격']);
      if (plannedPrice === null) throw new Error('예정가격 값을 읽지 못했습니다 (팝업 로딩 지연)');
      log(`예정가격: ${plannedPrice.toLocaleString('ko-KR')}원`);

      // PDF ② 팝업 [인쇄하기] → 인쇄용 새 창 → PDF
      const [printWin] = await Promise.all([
        ctx.waitForEvent('page', { timeout: 60000 }),
        page.$eval(SEL.rsvePrintBtn, el => el.click()),
      ]);
      await printWin.waitForLoadState('load').catch(() => {});
      await printWin.waitForFunction(() => document.body && /예정가격/.test(document.body.innerText), null, { timeout: 30000 }).catch(() => {});
      await printWin.waitForTimeout(3000);
      const rsvePdf = path.join(outDir, `나라장터_${bidNo}-${ord}_예비가격산정결과(예정가격).pdf`);
      await printWin.pdf({ path: rsvePdf, format: 'A4', landscape: true, printBackground: true });
      await printWin.close().catch(() => {});

      // 추정금액(공사예정금액) = 시공능력평가액 비교 기준 → 그 근거인 개찰결과 PDF를 첫 번째로
      const estimatedPrice = toWon(main['공사예정금액(추정금액)']);
      if (estimatedPrice === null) {
        throw new Error(`공사예정금액(추정금액) 값을 읽지 못했습니다 (화면 값: ${main['공사예정금액(추정금액)'] || '없음'})`);
      }
      const files = [fileInfo(resultPdf, '개찰결과(추정금액)'), fileInfo(rsvePdf, '예비가격산정결과(예정가격)')];
      files[0].textCheck = verifyPdfText(resultPdf, [bidNo, estimatedPrice.toLocaleString('en-US')]);
      files[1].textCheck = verifyPdfText(rsvePdf, [bidNo, plannedPrice.toLocaleString('en-US')]);
      log(`PDF 저장: ${files.map(f => f.path).join(', ')}`);

      // 입찰공고 상세 화면 PDF + 공고문/입찰안내서 붙임파일 수집 (실패해도 개찰결과 수집 성공 유지)
      let notice = null;
      if (withNotice) {
        notice = await collectG2bNotice(page, { bidNo, bidOrd: ord, outDir })
          .catch(e => ({ ok: false, error: String(e.message || e).split('\n')[0] }));
      }

      return {
        site: 'G2B',
        siteName: '나라장터',
        bidNo,
        bidOrd: ord,
        rebidNo: rsve['재입찰번호'] || null,
        title: rsve['입찰공고명'] || main['입찰공고명'] || null,
        agency: main['공고기관'] || null,
        demandAgency: main['수요기관'] || null,
        openedAt: rsve['실제개찰일시'] || main['실제개찰일시'] || null,
        plannedPrice,
        basePrice: toWon(rsve['기초금액']),
        estimatedPrice, // 공사예정금액(추정금액): 추정가격+부가세+관급자재
        // 시공능력평가액 비교 기준: 나라장터는 추정금액(공사예정금액) (계약법 시행규칙 제25조②)
        basis: { label: '추정금액', amount: estimatedPrice },
        matchedBy: givenNo ? 'number' : 'name',
        query,
        raw: { main, rsve, otherRows: rows.filter(r => r !== target).map(r => r.text), nameCandidates },
        sourceUrl: HOME,
        files,
        notice,
      };
    } catch (e) {
      // 원인 파악용: 실패 순간의 화면을 남긴다
      if (page && !e.fatal) await page.screenshot({ path: path.join(outDir, `debug_g2b_try${attempt}.png`), fullPage: true }).catch(() => {});
      throw e;
    } finally {
      await ctx.close().catch(() => {});
    }
  });
}

module.exports = { fetchG2B };
