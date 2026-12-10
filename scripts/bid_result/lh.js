// LH e-Bid(ebid.lh.or.kr) 개찰결과 수집
// 사람이 하는 순서 그대로: 개찰결과조회 → 공고번호 검색 → 해당 행 클릭 → [출력] → OZ 뷰어 [인쇄] → [확인] → PDF 다운로드
const path = require('path');
const { log, newContext, toWon, readFieldsInPage, verifyPdfText, fileInfo, withRetry, fatal, todaySlash } = require('./common');

const BASE = 'https://ebid.lh.or.kr';
const LIST_URL = `${BASE}/ebid.et.tp.cmd.TenderOpenListCmd.dev`;
const DETAIL_KEYS = ['공고번호', '입찰건명', '설계가격', '예정가격', '개찰일시', '기초금액', '가격점수제외금액(A)', '낙찰제외기준금액'];

async function gotoWithRetry(page, url) {
  return withRetry('LH 접속', 4, () => page.goto(url, { timeout: 45000, waitUntil: 'load' }));
}

const normName = s => (s || '').replace(/\s+/g, '');

// 목록에서 공고번호(또는 공고명)로 검색해 fn_dds_open(...) 인자를 가진 행들을 돌려준다
async function searchList(page, bidNum, bidName) {
  await gotoWithRetry(page, LIST_URL);
  await page.waitForSelector('form[name="sform"] input[name="s_bidNum"]', { timeout: 30000 });
  await page.evaluate(({ bidNum, bidName, from, to }) => {
    const f = document.sform;
    f.s_bidNum.value = bidNum || '';
    f.s_bidnmKor.value = bidNum ? '' : bidName;
    f.s_cstrtnJobGbCd.value = '';
    f.s_openDtm1.value = from;
    f.s_openDtm2.value = to;
  }, { bidNum, bidName, from: todaySlash(-730), to: todaySlash(0) });
  await Promise.all([
    page.waitForNavigation({ timeout: 60000, waitUntil: 'load' }),
    page.click('form[name="sform"] input.Limage'),
  ]);
  return page.evaluate(() => Array.from(document.querySelectorAll('tr[onclick^="fn_dds_open"]')).map((tr, idx) => {
    const args = (tr.getAttribute('onclick').match(/fn_dds_open\(([^)]*)\)/) || [])[1] || '';
    const a = args.split(',').map(s => s.trim().replace(/^'|'$/g, ''));
    const tds = Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim().replace(/\s+/g, ' '));
    return { idx, bidNum: a[0], degree: a[1], openFg: a[2], status: a[3], openCnt: Number(a[5] || 0), cells: tds };
  }));
}

async function fetchLH({ bidNum, degree, bidName, outDir, browser }) {
  if (!bidNum && !bidName) throw fatal('공고번호나 공고명 중 하나는 있어야 합니다', 'BAD_INPUT');
  if (bidNum && !/^\d{7}$/.test(bidNum)) throw fatal(`LH 공고번호는 숫자 7자리입니다: ${bidNum}`, 'BAD_INPUT');
  const givenNo = bidNum; // 공고명 검색이면 null — 시도마다 이 값에서 다시 시작
  return withRetry('LH 개찰결과', 3, async attempt => {
    bidNum = givenNo;
    const ctx = await newContext(browser);
    let page;
    try {
      page = await ctx.newPage();
      let alertMsg = null;
      page.on('dialog', d => { alertMsg = d.message(); d.dismiss().catch(() => {}); });

      log(`LH 목록 검색: ${bidNum || bidName}`);
      const listed = await searchList(page, bidNum, bidName);
      let nameCandidates = [];
      if (!bidNum) {
        // 공고명 검색: 입찰건명(4번째 칸)이 정확히 같은 행 우선, 서로 다른 공고번호가 둘 이상이면 중단
        const matches = listed.filter(r => normName(r.cells[3]).includes(normName(bidName)));
        const exact = matches.filter(r => normName(r.cells[3]) === normName(bidName));
        const pool = exact.length ? exact : matches;
        nameCandidates = matches.map(r => r.cells.join(' | '));
        const numbers = [...new Set(pool.map(r => r.bidNum))];
        if (!numbers.length) throw fatal(`LH 개찰결과 목록에 공고명 '${bidName}'이(가) 없습니다 (최근 2년 개찰분 기준).`, 'NOT_FOUND');
        if (numbers.length > 1) {
          throw fatal(
            `공고명 '${bidName}'에 해당하는 공고가 ${numbers.length}건입니다. 공고번호를 지정하세요: ${pool.map(r => r.cells.join(' | ')).join(' / ')}`,
            'AMBIGUOUS',
            { candidates: pool.map(r => ({ bidNo: r.bidNum, bidOrd: r.degree, title: r.cells[3] || null, text: r.cells.join(' | ') })) }
          );
        }
        bidNum = numbers[0];
        log(`공고명 → 공고번호 ${bidNum}${exact.length ? ' (공고명 정확히 일치)' : ' (공고명 부분 일치)'}`);
      }
      const rows = listed.filter(r => r.bidNum === bidNum);
      if (!rows.length) throw fatal(`LH 개찰결과 목록에 공고번호 ${bidNum}이(가) 없습니다 (최근 2년 개찰분 기준).`, 'NOT_FOUND');
      let row;
      if (degree) {
        row = rows.find(r => r.degree === degree);
        if (!row) throw fatal(`공고번호 ${bidNum}의 차수 ${degree}가 없습니다. 있는 차수: ${rows.map(r => r.degree).join(', ')}`, 'NOT_FOUND');
      } else {
        row = rows.slice().sort((a, b) => (Number(b.degree) - Number(a.degree)) || b.degree.localeCompare(a.degree))[0];
      }
      log(`대상: ${row.cells.join(' | ')} (차수 ${row.degree})`);
      if (row.status === '07') throw fatal(`유찰된 입찰공고입니다: ${bidNum}-${row.degree}`, 'FAILED_BID');
      if (row.openFg !== 'Y' || row.openCnt <= 0) throw fatal(`개찰내역이 비공개입니다: ${bidNum}-${row.degree}`, 'NOT_PUBLIC');

      // 행 클릭 → 상세
      await Promise.all([
        page.waitForNavigation({ timeout: 60000, waitUntil: 'load' }),
        page.locator('tr[onclick^="fn_dds_open"]').nth(row.idx).click(),
      ]);
      if (alertMsg) throw fatal(`LH 화면 알림: ${alertMsg}`, 'SITE_ALERT');

      const f = await page.evaluate(readFieldsInPage, { selector: null, keys: DETAIL_KEYS });
      if ((f['공고번호'] || '').replace(/\s/g, '') !== bidNum) {
        throw new Error(`상세 화면 공고번호 불일치: 요청 ${bidNum}, 화면 ${f['공고번호']}`);
      }
      const plannedPrice = toWon(f['예정가격']);
      if (plannedPrice === null) {
        throw new Error(`예정가격 값을 읽지 못했습니다 (화면 값: ${f['예정가격'] || '없음'})`);
      }
      log(`상세 확인: ${f['입찰건명']} / 예정가격 ${f['예정가격']}`);

      // [출력] → OZ 리포트 팝업
      const [viewer] = await Promise.all([
        ctx.waitForEvent('page', { timeout: 60000 }),
        page.click('input[type="button"][value="출력"]'),
      ]);
      await viewer.waitForSelector('input.btnPRINT', { timeout: 120000 });
      // 리포트 페이지 수("/ N")가 표시될 때까지 대기 = 렌더링 완료
      await viewer.waitForFunction(() => /\/\s*[1-9]\d*/.test(document.body.innerText), null, { timeout: 120000 }).catch(() => {});
      await viewer.waitForTimeout(3000);
      await viewer.click('input.btnPRINT');
      await viewer.waitForSelector('.ui-dialog button:has-text("확인")', { timeout: 30000 });
      const [download] = await Promise.all([
        viewer.waitForEvent('download', { timeout: 180000 }),
        viewer.click('.ui-dialog button:has-text("확인")'),
      ]);
      const pdfPath = path.join(outDir, `LH_${bidNum}-${row.degree}_개찰결과내역서.pdf`);
      await download.saveAs(pdfPath);
      const info = fileInfo(pdfPath, '개찰결과내역서');
      info.textCheck = verifyPdfText(pdfPath, [bidNum, plannedPrice.toLocaleString('en-US')]);
      log(`PDF 저장: ${pdfPath} (${info.bytes} bytes)`);

      return {
        site: 'LH',
        siteName: 'LH e-Bid 전자조달',
        bidNo: bidNum,
        bidOrd: row.degree,
        title: f['입찰건명'] || null,
        category: row.cells[1] || null,
        openedAt: f['개찰일시'] || null,
        plannedPrice,
        // 시공능력평가액 비교 기준: LH는 개찰결과 예정가격 (부서 업무관행, 2026-12-10 결정)
        basis: { label: '예정가격', amount: plannedPrice },
        basePrice: toWon(f['기초금액']),
        designPrice: toWon(f['설계가격']),
        matchedBy: givenNo ? 'number' : 'name',
        query: givenNo || bidName,
        raw: { ...f, otherRows: rows.filter(r => r !== row).map(r => r.cells.join(' | ')), nameCandidates },
        sourceUrl: LIST_URL,
        files: [info],
      };
    } catch (e) {
      if (page && !e.fatal) await page.screenshot({ path: path.join(outDir, `debug_lh_try${attempt}.png`), fullPage: true }).catch(() => {});
      throw e;
    } finally {
      await ctx.close().catch(() => {});
    }
  });
}

module.exports = { fetchLH };
