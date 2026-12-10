const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const { toWon, verifyPdfText, fatal, withRetry } = require('../scripts/bid_result/common');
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
    cap.parseArgs(['--company', '삼성물산', '--notice-text', '업종제한: 토목건축공사업(0001)']),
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
