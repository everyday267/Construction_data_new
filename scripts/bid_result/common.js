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
  return { kind, path: abs, name: path.basename(abs), mimeType: 'application/pdf', bytes: st.size, sha256: sha256(abs) };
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

function sanitizeFilename(name, fallback = 'attachment') {
  const cleaned = String(name || '').replace(/[\\/:*?"<>|\r\n]+/g, '_').trim();
  return cleaned || fallback;
}

function mimeTypeForFile(file) {
  const ext = path.extname(String(file || '')).toLowerCase();
  const map = {
    '.pdf': 'application/pdf',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.hwp': 'application/x-hwp',
    '.hwpx': 'application/vnd.hancom.hwpx',
    '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.txt': 'text/plain',
  };
  return map[ext] || 'application/octet-stream';
}

function attachmentInfo(file, kind) {
  const abs = path.resolve(file);
  const st = fs.statSync(abs);
  if (st.size <= 0) throw new Error(`빈 파일이 저장됨: ${abs}`);
  return {
    kind,
    path: abs,
    name: path.basename(abs),
    mimeType: mimeTypeForFile(abs),
    bytes: st.size,
    sha256: sha256(abs),
  };
}

// 공고 첨부파일 중 '공고문 / 입찰안내서' 위주로 선별 (설계도면·내역서 등 대용량 파일 제외)
const NOTICE_INCLUDE_RE = /공고문|공고서|입찰공고|재공고|정정공고|입찰안내서|입찰유의서|입찰설명서|공고설명서|입찰안내|참가자격|공고내용|과업안내/;
const NOTICE_EXCLUDE_RE = /설계도면|도면|시방서|물량내역|내역서|공내역|단가산출|단가표|수량산출|일위대가|안전보건|청렴|서약서|각서|자기평가|산출내역|설계서|예정공정|조감도|위치도|부록|서식집|참고자료/;
const DOC_EXT_PRIORITY = { '.pdf': 4, '.hwpx': 3, '.hwp': 2, '.docx': 1, '.doc': 1 };

function parseSizeBytes(sizeText) {
  if (typeof sizeText === 'number' && Number.isFinite(sizeText)) return sizeText;
  const s = String(sizeText || '').trim().toUpperCase();
  const m = s.match(/([\d,.]+)\s*(B|KB|MB|GB)?/);
  if (!m) return null;
  const num = Number(m[1].replace(/,/g, ''));
  if (!Number.isFinite(num)) return null;
  const mult = { B: 1, KB: 1024, MB: 1024 * 1024, GB: 1024 * 1024 * 1024 }[m[2] || 'B'] || 1;
  return Math.round(num * mult);
}

function selectNoticeAttachments(items, opts = {}) {
  const maxFiles = opts.maxFiles ?? 3;
  const maxSingleBytes = opts.maxSingleBytes ?? 10 * 1024 * 1024;
  const selected = [];
  const skipped = [];

  const candidates = [];
  for (const item of items || []) {
    const name = String(item.name || '').trim();
    const ext = path.extname(name).toLowerCase();
    const docType = String(item.docType || '').trim();
    const sizeBytes = parseSizeBytes(item.sizeBytes ?? item.size);
    const label = `${docType} ${name}`;

    if (sizeBytes !== null && sizeBytes > maxSingleBytes) {
      skipped.push({ name, reason: `용량 초과 (${(sizeBytes / 1024 / 1024).toFixed(1)}MB)` });
      continue;
    }
    if (NOTICE_EXCLUDE_RE.test(name)) {
      skipped.push({ name, reason: '도면·내역·서식 등 제외 대상' });
      continue;
    }
    const isDocExt = Object.prototype.hasOwnProperty.call(DOC_EXT_PRIORITY, ext);
    const isWhitelisted = NOTICE_INCLUDE_RE.test(label);
    if (!isDocExt && !isWhitelisted) {
      skipped.push({ name, reason: `문서 외 확장자 (${ext || '없음'})` });
      continue;
    }
    if (!isDocExt && /\.(zip|rar|7z|egg|alz|dwg|xls|xlsx)$/i.test(ext)) {
      skipped.push({ name, reason: `압축/도면/엑셀 파일 제외 (${ext})` });
      continue;
    }
    const stem = name.slice(0, ext ? -ext.length : name.length).replace(/\s+/g, '').toLowerCase();
    let score = (isWhitelisted ? 100 : 0) + (DOC_EXT_PRIORITY[ext] || 0);
    if (/공고문|공고서|입찰공고/.test(label)) score += 20;
    if (/입찰안내서|입찰설명서|공고설명서/.test(label)) score += 15;
    if (/summary/i.test(name)) score -= 10;
    candidates.push({ item, name, ext, stem, isWhitelisted, score });
  }

  // 같은 파일명(확장자만 다름, 예: 공고서.hwpx + 공고서.pdf) 중복 제거 → PDF 우선 1개
  const byStem = new Map();
  for (const c of candidates) {
    const prev = byStem.get(c.stem);
    if (!prev || (DOC_EXT_PRIORITY[c.ext] || 0) > (DOC_EXT_PRIORITY[prev.ext] || 0)) {
      if (prev) skipped.push({ name: prev.name, reason: `동일 문서 중복 (${c.ext} 우선)` });
      byStem.set(c.stem, c);
    } else {
      skipped.push({ name: c.name, reason: `동일 문서 중복 (${prev.ext} 우선)` });
    }
  }

  const deduped = Array.from(byStem.values());
  const whitelisted = deduped.filter(c => c.isWhitelisted).sort((a, b) => b.score - a.score);
  const pool = whitelisted.length ? whitelisted : deduped.sort((a, b) => b.score - a.score).slice(0, 2);

  for (const c of pool) {
    if (selected.length < maxFiles) selected.push(c.item);
    else skipped.push({ name: c.name, reason: `최대 첨부 수(${maxFiles}건) 초과` });
  }
  if (whitelisted.length) {
    for (const c of deduped) {
      if (!c.isWhitelisted) skipped.push({ name: c.name, reason: '공고문·입찰안내서 외 일반 첨부' });
    }
  }
  return { selected, skipped };
}

// 메일 첨부 목록을 정해진 순서로 만든다 — 발송 단계는 이 목록의 gmail 항목을 그대로 붙이기만 하면 된다.
//   ① 입찰공고 상세 화면 PDF(notice.noticePdf) → ② 입찰공고문 붙임파일(notice.attachments[], 평가기준 업종 근거 표시)
//   → ③ 개찰결과 PDF(files[])   (④ 시공능력 확인화면은 별도 단계 산출물이라 발송 때 뒤에 붙인다)
// 합계가 Gmail 한도(25MB, 인코딩 여유를 둬 24MB)를 넘으면 ②의 뒤쪽부터 빼고 사유를 남긴다(①·③ 증빙은 끝까지 유지).
const GMAIL_LIMIT_BYTES = 24 * 1024 * 1024;
function buildMailAttachments(result, { limitBytes = GMAIL_LIMIT_BYTES, exists = p => fs.existsSync(p) } = {}) {
  const notice = (result && result.notice) || {};
  const evalSource = result && result.evalIndustry && result.evalIndustry.sourceFile;
  const groups = [
    { role: '입찰공고 상세', items: notice.noticePdf ? [notice.noticePdf] : [] },
    { role: '입찰공고문', items: Array.isArray(notice.attachments) ? notice.attachments : [] },
    { role: '개찰결과', items: Array.isArray(result && result.files) ? result.files : [] },
  ];
  const picked = [];
  const skipped = [];
  const seen = new Set();
  for (const g of groups) {
    for (const it of g.items) {
      if (!it || !it.path || !it.sha256) { skipped.push({ name: it && it.name, role: g.role, reason: '경로·sha256 없음' }); continue; }
      if (seen.has(it.path)) continue;
      if (!exists(it.path)) { skipped.push({ name: it.name, role: g.role, reason: '파일 없음' }); continue; }
      seen.add(it.path);
      const name = it.name || path.basename(it.path);
      const role = g.role === '입찰공고문' && evalSource && name === evalSource ? '입찰공고문(평가기준 업종 근거)' : g.role;
      picked.push({
        role, name, path: it.path, bytes: it.bytes || 0, mimeType: it.mimeType || mimeTypeForFile(name), sha256: it.sha256,
        gmail: { content: `sha256:${it.sha256}:${it.path}`, filename: name, mimeType: it.mimeType || mimeTypeForFile(name) },
      });
    }
  }
  let total = picked.reduce((a, b) => a + (b.bytes || 0), 0);
  // 한도 초과 시 ② 입찰공고문부터 뒤쪽 순으로 뺀다 (평가기준 업종 근거 파일은 마지막까지 남긴다)
  const removable = picked.filter(p => p.role === '입찰공고문').reverse().concat(picked.filter(p => p.role === '입찰공고문(평가기준 업종 근거)'));
  for (const r of removable) {
    if (total <= limitBytes) break;
    picked.splice(picked.indexOf(r), 1);
    total -= r.bytes || 0;
    skipped.push({ name: r.name, role: r.role, reason: `Gmail 첨부 한도(${Math.round(limitBytes / 1048576)}MB) 초과` });
  }
  return { attachments: picked, skipped, totalBytes: total, overLimit: total > limitBytes };
}

module.exports = {
  UA, log, newContext, toWon, sha256, readFieldsInPage, verifyPdfText, fileInfo, withRetry, fatal, todaySlash,
  sanitizeFilename, mimeTypeForFile, attachmentInfo, parseSizeBytes, selectNoticeAttachments, buildMailAttachments,
};
