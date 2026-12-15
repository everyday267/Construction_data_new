#!/usr/bin/env python3
"""입찰공고문에서 '평가기준 업종'(심사·평가 대상 업종)과 시공능력 기준 문장을 뽑는다.

detect_trade.py 가 '참가 가능한 업종'(입찰참가자격·업종제한)을 찾는다면, 이 스크립트는
'어느 업종(부문)의 시공능력평가액으로 심사·평가하는가'를 공고문 원문에서 찾는다.
예) 나라장터 종합심사낙찰제: 참가자격은 건축/토목/토목건축 3개 후보지만
    "심사대상 주업종은 건축공사업", "토목건축공사업자의 경우 건축 부문의 시공능력공시액을 기준"
    → 평가기준 업종 = 건축공사업, 토건 업체는 건축부문 평가액으로 비교.

사용법:
    python3 scripts/detect_eval_industry.py --bid-json <outDir>/result.json      # notice.attachments[] 를 읽음
    python3 scripts/detect_eval_industry.py --attachment 입찰공고문.hwp [--attachment ...]
출력(JSON):
    ok, industry(원문 업종명), standardSubs(23개 표준 공종명으로 맞춘 값), division(토건 업체의 평가 부문: 건축부문/토목분야 등),
    lookupSubs(시공능력 대조에 쓸 공종 — division 이 있으면 토목건축공사업 포함), notes(주의 문구),
    targetIndustry[], capabilityRule[], industryAmounts[], amountLines[], sourceFile, filesRead[], warnings[]
문장은 원문 그대로(줄바꿈만 공백으로) 싣는다 — 최종 해석은 사람이 한다.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import detect_trade  # noqa: E402  (같은 폴더의 공종 판별 모듈: 텍스트 추출·표준 공종 매칭 재사용)


def loose(word):
    """글자 사이 공백이 빠지거나 끼어도 맞도록 (PDF 추출은 띄어쓰기가 자주 사라진다)."""
    return r"\s*".join(map(re.escape, word))


Q = r"\s*[’'\"”]?\s*"  # ‘업종’은 처럼 따옴표가 끼는 경우
TARGET_PATTERNS = [
    loose("심사대상") + r"\s*(?:주\s*)?" + loose("업종"),
    loose("평가대상") + r"\s*" + loose("업종"),
    loose("적격심사") + r"\s*" + loose("대상업종"),
    loose("업종실적의") + r"\s*" + loose("평가대상"),
    loose("대상업종"),
    loose("업종") + Q + "은",
    loose("시공자격") + r"\s*" + loose("업종"),
]
CAPABILITY_PATTERNS = [loose("시공능력") + r"\s*(?:" + loose("평가액") + "|" + loose("공시액") + ")"]
END = r"\s*(?:" + loose("입니다") + "|" + loose("이며") + "|" + loose("이고") + r"|[.,]|$)"
INDUSTRY_CAPTURE = [
    loose("업종") + Q + "은" + r"\s*(.{2,60}?)" + END,
    loose("평가대상은") + r"\s*(.{2,60}?)" + END,
]
# 토목건축공사업자는 어느 부문 평가액으로 보는지: "토목건축공사업자의 경우 건축 부문", "토목건축공사업 업체는 토목분야"
DIVISION_RE = re.compile(
    loose("토목건축공사업") + r"\s*(?:자|업체)?\s*(?:의\s*경우|는|은)?\s*(건\s*축|토\s*목)\s*(부\s*문|분\s*야)"
)


def sentences(text):
    """문장 단위로 자른다: '다.' / '니다' 끝, 또는 번호 항목(1.2.3. / 가. / 1)) 앞."""
    flat = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    flat = re.sub(r"\s{2,}", " ", flat)
    parts = re.split(
        r"(?<=다\.)\s+|(?<=니다)\s+(?=\S)|\s+(?=(?:\d+\.){1,4}\d*\s)|\s+(?=[가-하]\.\s)|\s+(?=\d+\)\s)", flat
    )
    return [p.strip() for p in parts if p and p.strip()]


def pick(sents, patterns, limit=6, cut=400):
    out = []
    for s in sents:
        if any(re.search(p, s) for p in patterns) and s not in out:
            out.append(s[:cut] if cut else s)
        if len(out) >= limit:
            break
    return out


def industry_amount_lines(text):
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.search(loose("업종별") + r"\s*" + loose("추정금액"), ln):
            out = []
            for nxt in lines[i + 1:i + 10]:
                if re.match(r"\s*(?:\d+\.){1,3}\d*\s*\S", nxt) and "원" not in nxt:
                    break
                if re.match(r"\s*[*※■□○◎]", nxt):  # 다음 소제목(* 공사현장 등)
                    break
                if nxt.strip():
                    out.append(re.sub(r"\s+", " ", nxt.strip()))
            return out
    return []


def amount_lines(text):
    flat = re.sub(r"\s*\n\s*", " ", text)
    out = []
    for m in re.finditer(loose("추정금액") + r"\s*[:：]\s*[\d,]+\s*원[^※]{0,200}", flat):
        s = m.group(0).strip()
        if s not in out:
            out.append(s[:300])
    return out[:3]


def analyze_text(text):
    sents = sentences(text)
    # 업종을 직접 말하는 문장(심사대상·평가대상·‘업종’은)이 먼저 오도록: 패턴 순서 → 짧은 문장 순
    full = sorted(pick(sents, TARGET_PATTERNS, limit=10, cut=None),
                  key=lambda x: (min(i for i, p in enumerate(TARGET_PATTERNS) if re.search(p, x)), len(x)))
    target = [x[:400] for x in full[:6]]
    industry = None
    for s in target:
        for cap in INDUSTRY_CAPTURE:
            m = re.search(cap, s)
            if m:
                industry = re.sub(r"\s+", " ", m.group(1)).strip(" \"“”'")
                break
        if industry:
            break
    standard = []
    if industry:
        trades, _ = detect_trade.scan_text_for_trades(industry, mode="formal")
        standard = [t["sub"] for t in trades]
        if not standard:  # "토목", "건축"처럼 업종명 일부만 쓴 경우
            short = {"건축": "건축공사업", "토목": "토목공사업", "조경": "조경공사업"}
            standard = [short[industry]] if industry in short else []
    flat = re.sub(r"\s+", " ", text)
    dm = DIVISION_RE.search(flat)
    division = None
    if dm:
        division = re.sub(r"\s", "", dm.group(1)) + re.sub(r"\s", "", dm.group(2))
    # 조회(대조)용 공종: 토목건축공사업 업체를 특정 부문으로 평가하는 공고면 토건도 함께 조회해야 토건 업체가 빠지지 않는다
    lookup = list(standard)
    notes = []
    if division and "토목건축공사업" not in lookup:
        lookup.append("토목건축공사업")
    if division:
        notes.append(
            f"토목건축공사업 업체는 {division} 시공능력평가액으로 비교해야 합니다. 조회기 데이터에는 토건 전체 평가액만 있어 "
            "그대로 비교하면 실제보다 크게 잡힙니다 — 대한건설협회 공시의 토목/건축 분야액으로 확인하세요."
        )
    return {
        "industry": industry,
        "standardSubs": standard,
        "lookupSubs": lookup,
        "division": division,
        "notes": notes,
        "targetIndustry": target,
        "capabilityRule": pick(sents, CAPABILITY_PATTERNS),
        "industryAmounts": industry_amount_lines(text),
        "amountLines": amount_lines(text),
    }


def detect(attachments):
    files_read, warnings = [], []
    best = None
    for p in attachments:
        text, warns = detect_trade.extract_file_text(p)
        warnings.extend(warns)
        files_read.append({"file": str(p), "name": Path(p).name, "chars": len(text or "")})
        if not text:
            continue
        res = analyze_text(text)
        score = (res["industry"] is not None) * 10 + len(res["targetIndustry"]) + len(res["industryAmounts"])
        if best is None or score > best[0]:
            best = (score, res, Path(p).name)
    if best is None:
        return {"ok": False, "industry": None, "standardSubs": [], "lookupSubs": [], "division": None, "notes": [], "targetIndustry": [], "capabilityRule": [],
                "industryAmounts": [], "amountLines": [], "sourceFile": None, "filesRead": files_read,
                "warnings": warnings + ["공고문에서 평가기준 업종 문장을 찾지 못했습니다."]}
    _, res, name = best
    out = {"ok": bool(res["industry"] or res["targetIndustry"]), **res, "sourceFile": name, "filesRead": files_read, "warnings": warnings}
    if not res["industry"]:
        out["warnings"].append("업종명을 문장에서 잘라내지 못했습니다 — targetIndustry 원문 문장을 확인하세요.")
    return out


def attachments_from_bid_json(path):
    bid = json.loads(Path(path).read_text(encoding="utf-8"))
    notice = bid.get("notice") or {}
    out = []
    for ap in notice.get("attachments") or []:
        ap_path = ap.get("path") if isinstance(ap, dict) else ap
        if ap_path and Path(ap_path).exists():
            out.append(Path(ap_path))
    return out


def main():
    ap = argparse.ArgumentParser(description="입찰공고문에서 평가기준 업종·시공능력 기준 문장 추출")
    ap.add_argument("--bid-json", type=Path, help="fetch_bid_result.js 의 result.json (notice.attachments 사용)")
    ap.add_argument("--attachment", type=Path, action="append", default=[], help="공고문 파일 (PDF/HWPX/HWP/DOCX)")
    args = ap.parse_args()
    files = list(args.attachment)
    if args.bid_json:
        files += [p for p in attachments_from_bid_json(args.bid_json) if p not in files]
    if not files:
        ap.error("--bid-json(붙임파일 포함) 또는 --attachment 가 필요합니다")
    print(json.dumps(detect(files), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
