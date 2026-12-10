// 개찰결과 수집 공통 유틸 (LH·나라장터 공용)
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36';

function log(...args) {
  // 진행 로그는 stderr로 (stdout은 최종 JSON 전용)
  console.error(`[${new Date().toISOString().slice(11, 19)}]`, ...args);
}

async function newContext(browser) {
  return browser.newContext({
    acceptDownloads: true,
    locale: 'ko-KR',
    timezoneId: 'Asia/Seoul',
    viewport: { width: 1600, height: 1000 },
    userAgent: UA,
  });
}

// "1,174,254,000 원" → 1174254000 (숫자가 없으면 null)
// 앞에 "제1차" 같은 번호가 섞여도 금액("…원" 또는 콤마 구분 숫자)을 우선 추출한다.
function toWon(text) {
  if (text === null || text === undefined || text === '') return null;
  const compact = String(text).replace(/\s/g, '');
  const wonMatch = compact.match(/(\d[\d,]*)(?:\.\d+)?원/);
  if (wonMatch) return Number(wonMatch[1].replace(/,/g, ''));
  const commaMatch = compact.match(/\d{1,3}(?:,\d{3})+/);
  if (commaMatch) return Number(commaMatch[0].replace(/,/g, ''));
  const plainMatch = compact.match(/\d[\d,]*/);
  return plainMatch ? Number(plainMatch[0].replace(/,/g, '')) : null;
}

function sha256(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

// 브라우저 안에서 실행: th(항목명) 오른쪽 td의 값(입력칸 값 포함)을 읽는다.
// page.evaluate(readFieldsInPage, { selector, keys }) 형태로 사용.
function readFieldsInPage({ selector, keys }) {
  const root = selector ? document.querySelector(selector) : document;
  const out = {};
  if (!root) return out;
  const norm = s => (s || '').replace(/\s+/g, '');
  const cells = Array.from(root.querySelectorAll('th, td'));
  for (const k of keys) {
    // 화면에 보이는 칸을 우선 (WebSquare는 이전 화면을 숨긴 채 DOM에 남겨 둠)
    const matches = cells.filter(c => c.tagName === 'TH' && norm(c.innerText || c.textContent) === norm(k));
    const th = matches.find(c => c.offsetParent !== null) || matches[0];
    const td = th && th.nextElementSibling;
    if (!td) continue;
    const inputs = Array.from(td.querySelectorAll('input')).map(i => i.value).join(' ');
    out[k] = `${td.innerText || ''} ${inputs}`.replace(/\s+/g, ' ').trim();
  }
  return out;
}

// 받은 PDF에 공고번호·기준금액 등이 실제로 들어 있는지 텍스트로 확인 (python3 + pypdf 있을 때만)
// mustContain에 빈 값(null/false/undefined)이 들어오면 무시하지 않고 누락으로 판정한다.
function verifyPdfText(file, mustContain) {
  const missingInputs = [];
  const required = [];
  for (const item of mustContain || []) {
    if (item === null || item === undefined || item === false || String(item).trim() === '') {
      missingInputs.push('<필수 대조값 없음>');
    } else {
      required.push(String(item));
    }
  }
  if (missingInputs.length) {
    return { checked: true, ok: false, missing: missingInputs };
  }
  try {
    const script = 'import sys\nfrom pypdf import PdfReader\nr=PdfReader(sys.argv[1])\nprint("\\n".join((p.extract_text() or "") for p in r.pages))';
    const text = execFileSync('python3', ['-c', script, file], { encoding: 'utf-8', stdio: ['ignore', 'pipe', 'ignore'] });
    const flat = text.replace(/\s+/g, '');
    const missing = required.filter(s => !flat.includes(s.replace(/\s+/g, '')));
    return { checked: true, ok: missing.length === 0, missing };
  } catch (e) {
    return { checked: false, ok: null, reason: 'python3/pypdf 없음 또는 텍스트 추출 불가' };
  }
}

function fileInfo(file, kind) {
  const abs = path.resolve(file);
  const st = fs.statSync(abs);
  const head = fs.readFileSync(abs).subarray(0, 5).toString('latin1');
  if (head !== '%PDF-' || st.size < 2000) throw new Error(`PDF가 아닌 파일이 저장됨: ${abs} (${st.size} bytes)`);
  return { kind, path: abs, name: path.basename(abs), bytes: st.size, sha256: sha256(abs) };
}

async function withRetry(label, attempts, fn) {
  let lastErr;
  for (let i = 1; i <= attempts; i++) {
    try {
      return await fn(i);
    } catch (e) {
      lastErr = e;
      if (e && e.fatal) throw e; // 유찰·비공개·검색 결과 없음 등은 재시도해도 같음
      log(`${label} 실패 (${i}/${attempts}): ${String(e.message || e).split('\n')[0]}`);
    }
  }
  throw lastErr;
}

// 재시도해도 결과가 같은 오류 (공고 없음, 유찰, 비공개 등)
function fatal(message, code, extra = null) {
  const e = new Error(message);
  e.fatal = true;
  e.code = code;
  if (extra && typeof extra === 'object') Object.assign(e, extra);
  return e;
}

function todaySlash(offsetDays = 0) {
  const d = new Date(Date.now() + 9 * 3600 * 1000 + offsetDays * 86400 * 1000); // KST
  return d.toISOString().slice(0, 10).replace(/-/g, '/');
}

module.exports = { UA, log, newContext, toWon, sha256, readFieldsInPage, verifyPdfText, fileInfo, withRetry, fatal, todaySlash };
