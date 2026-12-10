// 한국도로공사 전자조달(ebid.ex.co.kr) 개찰결과 수집
// 사람이 하는 순서 그대로: 입찰 > 공사 > 입찰결과(공사) → 공고번호/공고명 검색 → 행 클릭(입찰결과 상세)
//   → [입찰실시결과] → "입찰결과" 창 [인쇄] → PDF
// 이 사이트의 [인쇄]는 jQuery printThis(결과표를 숨은 iframe에 복사해 브라우저 인쇄)라서,
// 그 iframe 내용을 붙잡아 헤드리스 크롬으로 PDF를 만든다(사람이 크롬 "PDF로 저장"을 고른 것과 같은 내용).
// 화면 메모: 목록 그리드는 캔버스(sc-grid)라 글자가 DOM에 없다 → 그리드가 이미 받은 데이터(getItems)로 행을 읽는다.
const fs = require('fs');
const path = require('path');
const {
  log, newContext, toWon, verifyPdfText, fileInfo, withRetry, fatal,
  sanitizeFilename, attachmentInfo, selectNoticeAttachments,
} = require('./common');

const HOME = 'https://ebid.ex.co.kr/';
const normName = s => (s || '').replace(/\s+/g, '');
const stripTags = s => (s || '').replace(/^(\s*\[[^\]]*\])+/, ''); // 앞쪽 [국제입찰], [긴급] 등 제거

// 화면에 보이는 글자 요소를 찾아 click(+hover) 이벤트를 보낸다 (좌표 클릭은 공지 팝업 배경막에 막힘)
function clickText(page, text, opts = {}) {
  return page.evaluate(({ text, minTop, maxLeft }) => {
    const e = Array.from(document.querySelectorAll('*')).find(e => e.children.length === 0 && e.offsetParent !== null
      && (e.innerText || '').trim() === text
      && e.getBoundingClientRect().top >= (minTop || 0) && e.getBoundingClientRect().left <= (maxLeft || 1e9));
    if (!e) return false;
    e.click();
    ['mouseover', 'mouseenter'].forEach(t => e.dispatchEvent(new MouseEvent(t, { bubbles: true })));
    return true;
  }, { text, ...opts });
}

// 라벨 오른쪽(같은 줄)의 입력칸 값 또는 글자를 읽는다
function valuesRightOf(page, labels) {
  return page.evaluate(labels => {
    const vis = e => e.offsetParent !== null && e.getBoundingClientRect().width > 0;
    const leaves = Array.from(document.querySelectorAll('*')).filter(e => e.children.length === 0 && vis(e));
    const inputs = Array.from(document.querySelectorAll('input, textarea')).filter(vis);
    const out = {};
    for (const L of labels) {
      const lab = leaves.find(e => (e.innerText || '').replace(/\s+/g, '') === L.replace(/\s+/g, ''));
      if (!lab) continue;
      const r = lab.getBoundingClientRect();
      const sameRow = el => { const q = el.getBoundingClientRect(); return Math.abs((q.top + q.bottom) / 2 - (r.top + r.bottom) / 2) < 14 && q.left > r.right - 2; };
      const inp = inputs.filter(sameRow).sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)[0];
      const txt = leaves.filter(e => e !== lab && sameRow(e) && (e.innerText || '').trim()).sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)[0];
      out[L] = (inp && inp.value) || (txt && txt.innerText.trim()) || '';
    }
    return out;
  }, labels);
}

async function openHome(page) {
  for (let i = 1; i <= 4; i++) {
    try {
      await page.goto(HOME, { timeout: 60000, waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.body && !document.body.hasAttribute('unresolved') && /현재서버시간/.test(document.body.innerText), null, { timeout: 90000 });
      await page.waitForTimeout(3000);
      return;
    } catch (e) {
      log(`도로공사 첫 화면 로딩 실패 (${i}/4): ${e.message.split('\n')[0]}`);
    }
  }
  throw new Error('한국도로공사 전자조달 첫 화면을 열지 못했습니다');
}

// 공지 팝업(Back/Forward 버튼이 있는 창)을 오른쪽 위 X로 닫는다
async function closeNotice(page) {
  for (let k = 0; k < 4; k++) {
    const pt = await page.evaluate(() => {
      const back = Array.from(document.querySelectorAll('*')).find(e => e.offsetParent !== null && (e.innerText || '').trim() === 'Back');
      if (!back) return null;
      let el = back; let win = null;
      while (el && el !== document.body) { const r = el.getBoundingClientRect(); if (r.width > 600 && r.height > 400) { win = r; break; } el = el.parentElement; }
      return win ? { x: win.right - 22, y: win.top - 20 } : null;
    }).catch(() => null);
    if (!pt) return;
    await page.mouse.click(pt.x, pt.y);
    await page.waitForTimeout(1000);
  }
}

const gridItems = page => page.evaluate(() => {
  const g = document.querySelector('sc-grid');
  const dp = g && g.getDataProvider && g.getDataProvider();
  return dp && dp.getItems ? dp.getItems().map(i => ({ no: i.noti_no, name: i.noti_nm, openDt: i.open_dt, notiDate: i.noti_date, bidCnt: i.bid_cnt, status: i.prog_sts })) : null;
});

// 검색 조건 입력 후 [검색], 그리드 데이터가 바뀔 때까지 대기
async function search(page, { no, name, fromDate }) {
  await page.evaluate(() => {
    const vis = e => e.offsetParent !== null && e.getBoundingClientRect().width > 0;
    const leaves = Array.from(document.querySelectorAll('*')).filter(e => e.children.length === 0 && vis(e));
    const inputs = Array.from(document.querySelectorAll('input')).filter(vis);
    const right = L => {
      const lab = leaves.find(e => (e.innerText || '').trim().replace(/^\*/, '') === L);
      if (!lab) return null;
      const r = lab.getBoundingClientRect();
      return inputs.filter(i => { const q = i.getBoundingClientRect(); return Math.abs((q.top + q.bottom) / 2 - (r.top + r.bottom) / 2) < 14 && q.left > r.right; })
        .sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)[0];
    };
    const mark = (el, k) => el && el.setAttribute('data-bidx', k);
    mark(right('공고번호'), 'no'); mark(right('공고명'), 'name'); mark(right('공고일자'), 'from');
  });
  for (const k of ['no', 'name', 'from']) {
    if (!(await page.$(`input[data-bidx="${k}"]`))) throw new Error(`검색 칸(${k})을 찾지 못했습니다 — 화면 구조 변경 확인`);
  }
  const typeInto = async (k, v) => {
    await page.click(`input[data-bidx="${k}"]`, { force: true });
    await page.keyboard.press('Control+A'); await page.keyboard.press('Backspace');
    if (v) await page.keyboard.type(v);
    await page.keyboard.press('Tab');
  };
  await typeInto('no', no || '');
  await typeInto('name', no ? '' : name);
  await typeInto('from', fromDate);
  const before = JSON.stringify(await gridItems(page));
  if (!(await clickText(page, '검색', { minTop: 150 }))) throw new Error('[검색] 버튼을 찾지 못했습니다');
  const t0 = Date.now();
  let items = null;
  while (Date.now() - t0 < 20000) {
    await page.waitForTimeout(1000);
    items = await gridItems(page);
    if (items && JSON.stringify(items) !== before) break;
  }
  await page.waitForTimeout(1000);
  return gridItems(page);
}

// 그리드 첫 행(공고명 칸)을 클릭해 입찰결과 상세를 연다. 상세의 공고번호가 요청과 같아질 때까지 확인.
async function openFirstRow(page, no) {
  for (const headerH of [36, 32, 40, 44]) {
    const pt = await page.evaluate(h => {
      const c = Array.from(document.querySelectorAll('sc-grid canvas')).find(c => c.offsetParent !== null);
      if (!c) return null;
      const r = c.getBoundingClientRect();
      return { x: r.left + Math.min(450, r.width / 3), y: r.top + h + 14 };
    }, headerH);
    if (!pt) throw new Error('결과 그리드를 찾지 못했습니다');
    await page.mouse.click(pt.x, pt.y);
    const t0 = Date.now();
    while (Date.now() - t0 < 25000) {
      await page.waitForTimeout(1500);
      const ok = await page.evaluate(n => /입찰결과\s*상세/.test(document.body.innerText)
        && Array.from(document.querySelectorAll('input')).some(i => i.offsetParent !== null && i.value === n), no).catch(() => false);
      if (ok) return;
    }
    log(`입찰결과 상세가 열리지 않아 다시 클릭 (헤더 높이 가정 ${headerH}px)`);
  }
  throw new Error(`입찰결과 상세(공고번호 ${no})가 열리지 않았습니다`);
}

// 도로공사 상세 화면의 #gridFile에서 공고문/입찰안내서 붙임파일을 Raonk 팝업으로 다운로드
async function downloadExAttachments(page, { bidNo, outDir }) {
  const fileItems = await page.evaluate(() => {
    const g = Array.from(document.querySelectorAll('sc-grid')).find(x => x.id === 'gridFile' && x.offsetParent !== null);
    const dp = g && g.getDataProvider && g.getDataProvider();
    if (!dp || !dp.getItems) return [];
    return dp.getItems().map((it, idx) => ({
      idx,
      name: (it.orgn_file_nm || it.rem || '').trim(),
      docType: (it.rem || '').trim(),
      sizeBytes: Number(it.att_file_siz) || null,
    }));
  });
  const { selected, skipped } = selectNoticeAttachments(fileItems);
  const attachments = [];
  let totalBytes = 0;
  const MAX_TOTAL = 15 * 1024 * 1024;

  for (const f of selected) {
    try {
      const beforeNames = new Set(page.frames().map(fr => fr.name()));
      await page.evaluate(rowIdx => {
        const g = Array.from(document.querySelectorAll('sc-grid')).find(x => x.id === 'gridFile' && x.offsetParent !== null);
        const dp = g.getDataProvider();
        const item = dp.getItems()[rowIdx];
        g.dataHost.callAttachPopup(item, { dataField: 'file_att_cnt', rowIndex: rowIdx }, dp);
      }, f.idx);

      let rf = null;
      const t0 = Date.now();
      while (Date.now() - t0 < 20000) {
        const cand = page.frames().filter(fr => /^raonkuploader_frame_/.test(fr.name()) && !beforeNames.has(fr.name()));
        const fallback = (Date.now() - t0 > 4000) ? page.frames().filter(fr => /^raonkuploader_frame_/.test(fr.name())) : [];
        rf = cand[cand.length - 1] || fallback[fallback.length - 1] || null;
        if (rf) {
          const hasBtn = await rf.$('#button_download_all').then(h => !!h).catch(() => false);
          if (hasBtn) break;
        }
        await page.waitForTimeout(500);
      }
      if (!rf) throw new Error('첨부파일 팝업(Raonk)을 찾지 못했습니다');
      await page.waitForTimeout(800);

      const [dl] = await Promise.all([
        page.waitForEvent('download', { timeout: 30000 }),
        rf.click('#button_download_all'),
      ]);
      const origName = sanitizeFilename(f.name || dl.suggestedFilename(), `notice_${f.idx}.hwp`);
      const savePath = path.join(outDir, `한국도로공사_${bidNo}_붙임_${origName}`);
      await dl.saveAs(savePath);
      const st = fs.statSync(savePath);
      if (st.size > 10 * 1024 * 1024 || totalBytes + st.size > MAX_TOTAL) {
        fs.unlinkSync(savePath);
        skipped.push({ name: f.name, reason: `다운로드 용량 초과 (${(st.size / 1024 / 1024).toFixed(1)}MB)` });
      } else {
        totalBytes += st.size;
        const ainfo = attachmentInfo(savePath, '입찰공고문');
        attachments.push(ainfo);
        log(`도로공사 붙임파일 저장: ${savePath} (${ainfo.bytes} bytes)`);
      }
      await page.evaluate(() => {
        const dialogs = Array.from(document.querySelectorAll('sc-dialog')).filter(d => d.offsetParent !== null);
        const top = dialogs[dialogs.length - 1];
        if (!top) return;
        const closeBtn = top.querySelector('.close, .title-close, [title="닫기"], [title="Close"], iron-icon[icon*="close"]');
        if (closeBtn) closeBtn.click();
      }).catch(() => {});
      await page.keyboard.press('Escape').catch(() => {});
      await page.waitForTimeout(600);
    } catch (e) {
      skipped.push({ name: f.name, reason: `다운로드 실패: ${String(e.message || e).split('\n')[0]}` });
    }
  }
  return { attachments, skipped };
}

async function fetchEX({ bidNo, bidName, months = 12, withNotice = true, outDir, browser }) {
  if (!bidNo && !bidName) throw fatal('공고번호나 공고명 중 하나는 있어야 합니다', 'BAD_INPUT');
  if (bidNo && !/^\d{9}$/.test(bidNo)) throw fatal(`한국도로공사 공고번호는 숫자 9자리입니다 (예: 202607709): ${bidNo}`, 'BAD_INPUT');
  const query = bidNo || bidName;
  const days = Math.min(364, Math.round(months * 30.4));
  const kst = new Date(Date.now() + 9 * 3600 * 1000 - days * 86400 * 1000);
  const fromDate = kst.toISOString().slice(0, 10).replace(/-/g, '/');

  return withRetry('도로공사 개찰결과', 3, async attempt => {
    const ctx = await newContext(browser);
    await ctx.addInitScript(() => { window.print = function () {}; }); // 혹시 모를 인쇄창 차단
    let page;
    try {
      page = await ctx.newPage();
      log('한국도로공사 전자조달 접속');
      await openHome(page);
      log('입찰 > 공사 > 입찰결과(공사)');
      await clickText(page, '입찰', { maxLeft: 200 }); await page.waitForTimeout(1200);
      await clickText(page, '공사', { minTop: 150, maxLeft: 300 }); await page.waitForTimeout(1500);
      if (!(await clickText(page, '입찰결과(공사)'))) throw new Error('입찰결과(공사) 메뉴를 찾지 못했습니다');
      await page.waitForFunction(() => document.querySelector('sc-grid') && /공고일자/.test(document.body.innerText), null, { timeout: 60000 });
      await page.waitForTimeout(4000);
      await closeNotice(page);

      log(`${bidNo ? '공고번호로' : '공고명으로'} 검색: ${query} (공고일자 ${fromDate}~)`);
      let items = await search(page, { no: bidNo, name: bidName, fromDate });
      if (!items) throw new Error('결과 그리드 데이터를 읽지 못했습니다');
      let no = bidNo;
      let nameCandidates = [];
      if (!no) {
        const matches = items.filter(i => normName(i.name).includes(normName(stripTags(bidName))));
        const exact = matches.filter(i => normName(stripTags(i.name)) === normName(stripTags(bidName)));
        const pool = exact.length ? exact : matches;
        nameCandidates = matches.map(i => `${i.no} ${i.name}`);
        const nos = [...new Set(pool.map(i => i.no))];
        if (!nos.length) throw fatal(`도로공사 입찰결과(공사)에 공고명 '${bidName}'이(가) 없습니다 (공고일자 ${fromDate} 이후).`, 'NOT_FOUND');
        if (nos.length > 1) {
          throw fatal(
            `공고명 '${bidName}'에 해당하는 공고가 ${nos.length}건입니다. 공고번호를 지정하세요: ${pool.map(i => `${i.no} ${i.name} (개찰 ${i.openDt})`).join(' / ')}`,
            'AMBIGUOUS',
            { candidates: pool.map(i => ({ bidNo: i.no, title: i.name, openedAt: i.openDt })) }
          );
        }
        no = nos[0];
        log(`공고명 → 공고번호 ${no}${exact.length ? ' (공고명 일치)' : ' (공고명 부분 일치)'}`);
      }
      let target = items.find(i => i.no === no);
      if (!target) throw fatal(`도로공사 입찰결과(공사)에 공고번호 ${no}이(가) 없습니다 (공고일자 ${fromDate} 이후).`, 'NOT_FOUND');
      if (items.length > 1 || items[0].no !== no) items = await search(page, { no, fromDate }); // 대상이 첫 행이 되도록
      if (!items || !items.length || items[0].no !== no) throw new Error('공고번호 재검색 결과가 맞지 않습니다');
      log(`대상: ${target.no} ${target.name} (개찰 ${target.openDt})`);

      await openFirstRow(page, no);
      await page.waitForTimeout(2000);
      const detail = await valuesRightOf(page, ['공고번호', '공고일자', '공고명', '설계금액', '예정가격', '입찰가격']);
      if (detail['공고번호'] !== no) throw new Error(`상세 화면 공고번호 불일치: 요청 ${no}, 화면 ${detail['공고번호']}`);
      log(`상세 확인: ${detail['공고명']} / 예정가격 ${detail['예정가격']}`);
      if (toWon(detail['예정가격']) === null) throw fatal(`예정가격이 없습니다(개찰 전·유찰 등). 상태: ${target.status}`, 'NOT_OPENED');

      // ① 입찰공고·개요 상세 화면 PDF (모달 열기 전 깨끗한 상태에서 저장)
      let noticePdf = null;
      if (withNotice) {
        try {
          const npPath = path.join(outDir, `한국도로공사_${no}_입찰공고및상세.pdf`);
          await page.pdf({ path: npPath, format: 'A4', landscape: true, printBackground: true });
          noticePdf = fileInfo(npPath, '입찰공고상세');
          noticePdf.mimeType = 'application/pdf';
          log(`도로공사 상세 PDF 저장: ${npPath} (${noticePdf.bytes} bytes)`);
        } catch (e) {
          log(`도로공사 상세 PDF 저장 실패(계속 진행): ${String(e.message || e).split('\n')[0]}`);
        }
      }

      // [입찰실시결과] → "입찰결과" 창
      if (!(await clickText(page, '입찰실시결과'))) throw new Error('[입찰실시결과] 버튼을 찾지 못했습니다');
      await page.waitForFunction(() => { const p = document.getElementById('print_page'); return p && p.offsetParent !== null && /입찰건명/.test(p.innerText) && /\d{1,3}(,\d{3}){2,}/.test(p.innerText); }, null, { timeout: 60000 });
      await page.waitForTimeout(1500);
      const pr = await page.evaluate(() => {
        const p = document.getElementById('print_page');
        const clean = s => (s || '').replace(/\s+/g, ' ').trim();
        const thv = L => { const th = Array.from(p.querySelectorAll('th')).find(t => clean(t.innerText).replace(/\s/g, '') === L); return th && th.nextElementSibling ? clean(th.nextElementSibling.innerText) : ''; };
        const row = Array.from(p.querySelectorAll('tr')).map(tr => Array.from(tr.querySelectorAll('td')).map(td => clean(td.innerText))).find(c => c.length >= 9 && /^\d+$/.test(c[0]));
        return { title: thv('1.입찰건명'), openedAt: thv('2.개찰일시'), row: row || null };
      });
      if (!pr.row) throw new Error('입찰결과 표를 읽지 못했습니다');
      const [reg, part, design, planned, winning, , , , winner, rank, note] = pr.row;
      const plannedPrice = toWon(planned);
      if (plannedPrice !== toWon(detail['예정가격'])) throw new Error(`예정가격 불일치: 상세 ${detail['예정가격']}, 입찰결과표 ${planned}`);
      if (!normName(stripTags(detail['공고명'])).includes(normName(pr.title)) && !normName(pr.title).includes(normName(stripTags(detail['공고명'])))) {
        throw new Error(`입찰결과표 건명 불일치: 상세 ${detail['공고명']}, 결과표 ${pr.title}`);
      }

      // [인쇄] → printThis 숨은 iframe을 붙잡아 PDF로
      let captured = null;
      const grab = async f => {
        for (let t = 0; t < 60 && !captured; t++) {
          try { const html = await f.content(); if (/입찰건명/.test(html) && html.length > 3000) { captured = html; break; } } catch (e) { break; }
          await new Promise(r => setTimeout(r, 100));
        }
      };
      page.on('frameattached', f => { grab(f); });
      const pb = await page.evaluate(() => {
        const r = Array.from(document.querySelectorAll('sc-button, button, span')).filter(e => e.offsetParent !== null && (e.innerText || '').trim() === '인쇄')
          .map(e => e.getBoundingClientRect()).filter(r => r.width > 0).sort((a, b) => b.top - a.top)[0];
        return r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null;
      });
      if (!pb) throw new Error('입찰결과 창의 [인쇄] 버튼을 찾지 못했습니다');
      await page.mouse.click(pb.x, pb.y);
      for (let t = 0; t < 20 && !captured; t++) await page.waitForTimeout(500);
      if (!captured) throw new Error('인쇄 내용을 붙잡지 못했습니다 (printThis iframe)');
      const pp = await ctx.newPage();
      await pp.setContent(captured.replace(/<head([^>]*)>/i, `<head$1><base href="${HOME}">`), { waitUntil: 'networkidle', timeout: 60000 }).catch(() => {});
      await pp.waitForTimeout(1500);
      const pdfPath = path.join(outDir, `한국도로공사_${no}_입찰결과.pdf`);
      await pp.pdf({ path: pdfPath, format: 'A4', landscape: true, printBackground: true });
      const info = fileInfo(pdfPath, '입찰결과(예정가격)');
      info.mimeType = 'application/pdf';
      info.textCheck = verifyPdfText(pdfPath, [pr.title, pr.openedAt, plannedPrice.toLocaleString('en-US')]);
      log(`PDF 저장: ${pdfPath} (${info.bytes} bytes)`);

      // ② 입찰결과 창 닫고 #gridFile 공고문 붙임파일 다운로드
      let notice = null;
      if (withNotice) {
        try {
          await page.keyboard.press('Escape').catch(() => {});
          await page.evaluate(() => {
            const p = document.getElementById('print_page');
            let el = p;
            while (el && el !== document.body) {
              const closeBtn = el.querySelector('.close, [title="닫기"], [title="Close"]');
              if (closeBtn) { closeBtn.click(); break; }
              el = el.parentElement;
            }
          }).catch(() => {});
          await page.waitForTimeout(1000);
          const { attachments, skipped } = await downloadExAttachments(page, { bidNo: no, outDir });
          notice = {
            ok: !!(noticePdf || attachments.length),
            sourceUrl: HOME,
            licenseText: null,
            jointVentureMethod: null,
            noticePdf,
            attachments,
            skippedAttachments: skipped,
          };
        } catch (e) {
          notice = { ok: false, noticePdf, attachments: [], error: String(e.message || e).split('\n')[0] };
        }
      }

      return {
        site: 'EX',
        siteName: '한국도로공사 전자조달',
        bidNo: no,
        bidOrd: null,
        title: detail['공고명'] || target.name,
        noticeDate: detail['공고일자'] || null,
        openedAt: pr.openedAt || null,
        plannedPrice,
        // 시공능력평가액 비교 기준: 도로공사는 예정가격 (부서 업무관행, 2026-12-10 결정)
        basis: { label: '예정가격', amount: plannedPrice },
        designPrice: toWon(design),
        winningPrice: toWon(winning),
        winner: winner || null,
        rank: rank || null,
        registered: Number(reg) || null,
        participants: Number(part) || null,
        resultNote: note || null,
        matchedBy: bidNo ? 'number' : 'name',
        query,
        raw: { detail, printTable: pr, nameCandidates },
        sourceUrl: HOME,
        files: [info],
        notice,
      };
    } catch (e) {
      if (page && !e.fatal) await page.screenshot({ path: path.join(outDir, `debug_ex_try${attempt}.png`), fullPage: true }).catch(() => {});
      throw e;
    } finally {
      await ctx.close().catch(() => {});
    }
  });
}

module.exports = { fetchEX };
