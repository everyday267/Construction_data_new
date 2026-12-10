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
