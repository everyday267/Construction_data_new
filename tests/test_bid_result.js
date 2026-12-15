const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const {
  toWon, verifyPdfText, fatal, withRetry,
  sanitizeFilename, mimeTypeForFile, parseSizeBytes, selectNoticeAttachments, buildMailAttachments,
} = require('../scripts/bid_result/common');
const ROOT = path.resolve(__dirname, '..');

test('toWon parses Korean currency strings and avoids leading sequence numbers', () => {
  assert.equal(toWon('1,174,254,000 원'), 1174254000);
  assert.equal(toWon('제1차 1,174,254,000원'), 1174254000);
  assert.equal(toWon('제2호 (참고) 52,300,000'), 52300000);
  assert.equal(toWon('500,000.5원'), 500000);
  assert.equal(toWon('12345'), 12345);
  assert.equal(toWon('없음'), null);
  assert.equal(toWon(''), null);
  assert.equal(toWon(null), null);
});

test('verifyPdfText fails explicitly when required tokens are missing/falsy', () => {
  const res1 = verifyPdfText('/nonexistent.pdf', ['R26BK01883284', null]);
  assert.equal(res1.checked, true);
  assert.equal(res1.ok, false);
  assert.deepEqual(res1.missing, ['<필수 대조값 없음>']);

  const res2 = verifyPdfText('/nonexistent.pdf', ['R26BK01883284', false]);
  assert.equal(res2.checked, true);
  assert.equal(res2.ok, false);
});

test('fatal attaches code and extra metadata; withRetry does not retry fatal errors', async () => {
  let calls = 0;
  await assert.rejects(
    () => withRetry('test', 3, async () => {
      calls++;
      throw fatal('후보 여러 건', 'AMBIGUOUS', { candidates: [{ bidNo: '1' }, { bidNo: '2' }] });
    }),
    err => err.fatal === true && err.code === 'AMBIGUOUS' && err.candidates.length === 2
  );
  assert.equal(calls, 1);

  let retryCalls = 0;
  const val = await withRetry('transient', 3, async () => {
    retryCalls++;
    if (retryCalls < 2) throw new Error('temporary network error');
    return 'ok';
  });
  assert.equal(val, 'ok');
  assert.equal(retryCalls, 2);
});

test('selectNoticeAttachments prioritizes notice/guide docs, deduplicates same stem favoring PDF, and excludes bulky drawings', () => {
  assert.equal(parseSizeBytes('285.1 KB'), Math.round(285.1 * 1024));
  assert.equal(parseSizeBytes('1.5 MB'), Math.round(1.5 * 1024 * 1024));
  assert.equal(parseSizeBytes(141824), 141824);
  assert.equal(mimeTypeForFile('입찰공고문.hwp'), 'application/x-hwp');
  assert.equal(mimeTypeForFile('공고설명서.hwpx'), 'application/vnd.hancom.hwpx');
  assert.equal(mimeTypeForFile('입찰공고.pdf'), 'application/pdf');
  assert.equal(sanitizeFilename('공고/문:테스트*.hwp'), '공고_문_테스트_.hwp');

  const items = [
    { name: '입찰공고설명서_고양탄현.hwpx', docType: '공고서', size: '285 KB' },
    { name: '입찰공고설명서_고양탄현.pdf', docType: '공고서', size: '410 KB' },
    { name: '입찰안내서.hwp', docType: '입찰안내', size: '1.2 MB' },
    { name: '설계도면.zip', docType: '도면', size: '5.0 MB' },
    { name: '단가산출서.pdf', docType: '내역서', size: '3.0 MB' },
    { name: '설계안전보건대장.hwp', docType: '기타', size: '1.1 MB' },
    { name: '입찰공고문_초대용량.pdf', docType: '공고서', size: '18.5 MB' },
    { name: '일반참고문서.hwp', docType: '기타', size: '120 KB' },
  ];
  const { selected, skipped } = selectNoticeAttachments(items);
  assert.deepEqual(selected.map(x => x.name), ['입찰공고설명서_고양탄현.pdf', '입찰안내서.hwp']);
  assert.ok(skipped.some(s => s.name === '입찰공고설명서_고양탄현.hwpx' && s.reason.includes('중복')));
  assert.ok(skipped.some(s => s.name === '설계도면.zip'));
  assert.ok(skipped.some(s => s.name === '단가산출서.pdf'));
  assert.ok(skipped.some(s => s.name === '입찰공고문_초대용량.pdf' && s.reason.includes('용량')));
  assert.ok(skipped.some(s => s.name === '일반참고문서.hwp'));

  // 화이트리스트 명칭이 없는 경우 문서 확장자 상위 최대 2건 폴백
  const fallbackRes = selectNoticeAttachments([
    { name: '제1공구_안내.pdf', size: '500 KB' },
    { name: '첨부2.hwp', size: '200 KB' },
    { name: '첨부3.hwp', size: '100 KB' },
  ]);
  assert.equal(fallbackRes.selected.length, 2);
  assert.equal(fallbackRes.selected[0].name, '제1공구_안내.pdf');
});

test('fetch_bid_result CLI rejects BAD_INPUT before creating outDir', () => {
  const tmpOut = path.join(os.tmpdir(), `bid_result_test_${Date.now()}`);
  const proc = spawnSync(
    process.execPath,
    [path.join(ROOT, 'scripts/bid_result/fetch_bid_result.js'), 'lh', 'INVALID', '--out', tmpOut],
    { encoding: 'utf-8' }
  );
  assert.equal(proc.status, 2);
  const parsed = JSON.parse(proc.stdout);
  assert.equal(parsed.ok, false);
  assert.equal(parsed.errorCode, 'BAD_INPUT');
  assert.equal(fs.existsSync(tmpOut), false);
});

const cap = require('../scripts/bid_result/capture_capability_html');

test('capture_capability_html parses multi options, strips share suffix, and matches subs', () => {
  const opt = cap.parseArgs(['--company', '삼성물산:60', '--company', '현대건설:40%', '--sub', '토목건축', '--format', 'both']);
  assert.deepEqual(opt.company, ['삼성물산:60', '현대건설:40%']);
  assert.deepEqual(opt.sub, ['토목건축']);
  assert.equal(cap.stripShareSuffix('삼성물산:60'), '삼성물산');
  assert.equal(cap.stripShareSuffix('현대건설:40%'), '현대건설');

  const { matched, unmatched } = cap.matchSubOptions(['토목건축공사업', '토목공사업', '전기공사업'], ['토목건축', '없는공종']);
  assert.deepEqual(matched, ['토목건축공사업']);
  assert.deepEqual(unmatched, ['없는공종']);
});

test('capture_capability_html resolves bid-json, latest HTML, and rejects invalid CLI inputs', () => {
  const latestHtml = cap.findLatestHtml(ROOT);
  assert.ok(latestHtml && latestHtml.endsWith('_v5.html'));

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cap_test_'));
  const bidFile = path.join(tmpDir, 'result.json');
  fs.writeFileSync(bidFile, JSON.stringify({
    ok: true,
    site: 'EX',
    siteName: '한국도로공사 전자조달',
    bidNo: '202607709',
    title: '테스트 고속국도 공사',
    winner: '현대건설(주)',
    basis: { label: '예정가격', amount: 150000000000 },
  }));

  const cfg = cap.resolveOptions(cap.parseArgs(['--bid-json', bidFile]), ROOT);
  assert.equal(cfg.error, undefined);
  assert.equal(cfg.format, 'both');
  assert.deepEqual(cfg.companies, ['현대건설(주)']);
  assert.equal(cfg.basisWon, 150000000000);
  assert.equal(cfg.outDir, tmpDir);

  const proc = spawnSync(
    process.execPath,
    [path.join(ROOT, 'scripts/bid_result/capture_capability_html.js'), '--format', 'gif', '--company', '현대건설'],
    { encoding: 'utf-8' }
  );
  assert.equal(proc.status, 2);
  assert.equal(JSON.parse(proc.stdout).errorCode, 'BAD_INPUT');
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

test('capture_capability_html auto-detects trades via --auto-sub and --notice-text', () => {
  const cfg1 = cap.resolveOptions(
    cap.parseArgs(['--company', '삼성물산', '--notice-text', '업종제한: 토목건축공사업(0003)']),
    ROOT
  );
  assert.equal(cfg1.error, undefined);
  assert.deepEqual(cfg1.subs, ['토목건축공사업']);
  assert.equal(cfg1.tradeDetection.confidence, 'high');

  const cfg2 = cap.resolveOptions(
    cap.parseArgs(['--company', '현대건설', '--auto-sub', '--title', '남양주진접2 A-1BL 아파트 가스시설공사']),
    ROOT
  );
  assert.equal(cfg2.error, undefined);
  assert.deepEqual(cfg2.subs, ['기계설비·가스공사업']);
  assert.equal(cfg2.tradeDetection.confidence, 'low');
  assert.equal(cfg2.contractType, 'standalone');

  const cfg3 = cap.resolveOptions(
    cap.parseArgs(['--company', '삼성물산:60', '--company', '현대건설:40', '--sub', '토목건축']),
    ROOT
  );
  assert.equal(cfg3.error, undefined);
  assert.equal(cfg3.contractType, 'jv');
});

test('buildMailAttachments orders notice PDF → notice docs (eval source marked) → result PDFs and builds Gmail refs', () => {
  const ent = (name, bytes) => ({ name, path: `/x/${name}`, bytes, sha256: 'a'.repeat(64), mimeType: name.endsWith('.hwp') ? 'application/x-hwp' : 'application/pdf' });
  const result = {
    notice: { noticePdf: ent('상세.pdf', 100), attachments: [ent('입찰공고문.hwp', 200), ent('입찰안내서.pdf', 300)] },
    files: [ent('개찰결과.pdf', 50), ent('상세.pdf', 100)],   // 중복 경로는 한 번만
    evalIndustry: { sourceFile: '입찰공고문.hwp' },
  };
  const m = buildMailAttachments(result, { exists: () => true });
  assert.deepEqual(m.attachments.map(a => a.role), ['입찰공고 상세', '입찰공고문(평가기준 업종 근거)', '입찰공고문', '개찰결과']);
  assert.deepEqual(m.attachments.map(a => a.name), ['상세.pdf', '입찰공고문.hwp', '입찰안내서.pdf', '개찰결과.pdf']);
  assert.equal(m.totalBytes, 650);
  assert.deepEqual(m.attachments[1].gmail, { content: `sha256:${'a'.repeat(64)}:/x/입찰공고문.hwp`, filename: '입찰공고문.hwp', mimeType: 'application/x-hwp' });
  assert.deepEqual(m.skipped, []);
});

test('buildMailAttachments trims notice docs (eval source last) over the Gmail limit and skips missing files', () => {
  const ent = (name, bytes) => ({ name, path: `/x/${name}`, bytes, sha256: 'b'.repeat(64), mimeType: 'application/pdf' });
  const result = {
    notice: { noticePdf: ent('상세.pdf', 10), attachments: [ent('근거.pdf', 40), ent('기타1.pdf', 40), ent('기타2.pdf', 40)] },
    files: [ent('개찰결과.pdf', 10), ent('없음.pdf', 5)],
    evalIndustry: { sourceFile: '근거.pdf' },
  };
  const m = buildMailAttachments(result, { limitBytes: 70, exists: p => !p.endsWith('없음.pdf') });
  assert.deepEqual(m.attachments.map(a => a.name), ['상세.pdf', '근거.pdf', '개찰결과.pdf']);
  assert.equal(m.totalBytes, 60);
  assert.equal(m.overLimit, false);
  assert.deepEqual(m.skipped.map(x => x.name).sort(), ['기타1.pdf', '기타2.pdf', '없음.pdf'].sort());
  assert.ok(m.skipped.find(x => x.name === '없음.pdf').reason.includes('파일 없음'));
  assert.ok(m.skipped.find(x => x.name === '기타2.pdf').reason.includes('한도'));
});
