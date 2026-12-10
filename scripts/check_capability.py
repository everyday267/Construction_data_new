#!/usr/bin/env python3
"""개찰결과 기준금액(또는 직접 입력 금액) ↔ 시공능력평가액 원스톱 대조 CLI.

공사이행 보증서 검토 시, 개별 업체가 기준금액(추정금액/예정가격)을 단독으로 감당할 수 있는지
(및 공동수급체 지분율 지정 시 지분금액 충족 여부)를 즉시 판정한다.

사용법:
    # 1) fetch_bid_result.js 결과 JSON과 업체명 대조 (도로공사처럼 winner가 있으면 --company 생략 가능)
    python3 scripts/check_capability.py --bid-json data/bid_result/.../result.json --company "현대건설"
    python3 scripts/check_capability.py --bid-json data/bid_result/.../result.json --company "삼성물산:60" --company "현대건설:40" --sub 토목건축

    # 2) 기준금액 직접 입력 대조 (--amount 원 단위 / --amount-m 백만원 단위)
    python3 scripts/check_capability.py --amount 150000000000 --company "현대건설" --sub 토목건축
    python3 scripts/check_capability.py --amount-m 150000 --company "에스케이티엔에스" --sub 정보통신

    # 3) 출력 형식: markdown(기본), text, json
    python3 scripts/check_capability.py --amount-m 50000 --company "삼성물산" --format json
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import normalize as norm_mod  # noqa: E402

CORP_RE = re.compile(r"주식회사|유한회사|합자회사|합명회사|사단법인|재단법인|[(\（]\s*[주유합사재]\s*[)\）]|[㈜㈲]")


def normalize_company_name(name):
    """법인 표기((주), 주식회사 등)와 공백을 제거해 비교용 문자열 생성."""
    s = CORP_RE.sub("", name or "")
    return re.sub(r"\s+", "", s).lower()


def parse_company_spec(spec):
    """'업체명' 또는 '업체명:지분율' 파싱 → (name, share_pct_or_None)."""
    m = re.match(r"^(.*?):(\d+(?:\.\d+)?)%?$", spec.strip())
    if m:
        pct = float(m.group(2))
        if not (0 < pct <= 100):
            raise SystemExit(f"오류: 지분율은 0 초과 100 이하여야 합니다: {spec}")
        return m.group(1).strip(), pct
    return spec.strip(), None


def load_records(data_path=None, raw_dir=None):
    """data/normalized.json이 있으면 읽고, 없으면 raw/*.csv에서 즉시 정규화 로드."""
    dp = Path(data_path) if data_path else norm_mod.OUT_PATH
    if dp.exists() and raw_dir is None:
        return json.loads(dp.read_text(encoding="utf-8"))
    errors, warnings, records = [], [], []
    rdir = Path(raw_dir) if raw_dir else norm_mod.RAW_DIR
    for src in norm_mod.SOURCES:
        recs = norm_mod.load_source(src, errors, warnings, raw_dir=rdir)
        if recs:
            records.extend(recs)
    if errors:
        raise SystemExit("데이터 로드 실패:\n" + "\n".join(errors))
    return records


def match_company(records, query, subs=None, exact_only=False):
    """업체명 정규화 일치 우선, 없으면 부분 일치로 검색. (matches, match_type) 반환."""
    q_raw = query.strip()
    q_norm = normalize_company_name(q_raw)
    if not q_norm:
        return [], "none"

    pool = records
    if subs:
        sub_norms = [re.sub(r"\s+", "", s).lower() for s in subs]
        pool = [
            r for r in pool
            if any(sn in re.sub(r"\s+", "", f"{r['cat']} {r['sub']}").lower() for sn in sub_norms)
        ]

    exact = [r for r in pool if normalize_company_name(r["name"]) == q_norm]
    if exact:
        return exact, "exact"
    if exact_only:
        return [], "none"
    partial = [r for r in pool if q_raw in r["name"] or q_norm in normalize_company_name(r["name"])]
    return partial, ("partial" if partial else "none")


def evaluate_company(records, company_name, basis_won, share_pct=None, subs=None, exact_only=False):
    """단일 업체에 대한 시공능력평가액 vs 기준금액 대조 결과 생성."""
    basis_m = basis_won / 1_000_000 if basis_won is not None else None
    share_m = (basis_m * share_pct / 100.0) if (basis_m is not None and share_pct is not None) else None

    matches, match_type = match_company(records, company_name, subs=subs, exact_only=exact_only)
    cat_order = {"종합건설": 0, "전문건설": 1, "기계설비": 2, "소방설비": 3, "전기설비": 4, "정보통신": 5}
    matches.sort(key=lambda r: (cat_order.get(r["cat"], 9), r["sub"], r["rank"] if r["rank"] is not None else 10**9))

    # 동명이사(서로 다른 상호·대표자·소재지 조합) 감지
    distinct_entities = {(r["name"], r["rep"], r["addr"]) for r in matches}
    multi_entity_warning = len(distinct_entities) > 1

    rows = []
    for r in matches:
        amt = r.get("amt")
        standalone = None
        share_eval = None
        if basis_m is not None and basis_m > 0 and amt is not None:
            standalone = {
                "pass": amt >= basis_m,
                "ratio": round(amt / basis_m, 2),
                "diffMillion": round(amt - basis_m),
            }
        if share_m is not None and share_m > 0 and amt is not None:
            share_eval = {
                "shareAmountMillion": round(share_m),
                "pass": amt >= share_m,
                "ratio": round(amt / share_m, 2),
                "diffMillion": round(amt - share_m),
            }
        rows.append({
            "cat": r["cat"],
            "sub": r["sub"],
            "name": r["name"],
            "rep": r["rep"],
            "addr": r["addr"],
            "reg": r["reg"],
            "amtMillion": amt,
            "rank": r["rank"],
            "standalone": standalone,
            "shareEval": share_eval,
        })

    return {
        "query": company_name,
        "sharePct": share_pct,
        "matchType": match_type,
        "multiEntityWarning": multi_entity_warning,
        "distinctEntityCount": len(distinct_entities),
        "count": len(rows),
        "rows": rows,
    }


def fmt_judge(ev):
    if not ev:
        return "-"
    mark = "충족" if ev["pass"] else "미달"
    sign = "+" if ev["diffMillion"] >= 0 else ""
    return f"{mark} ({ev['ratio']:.2f}배, {sign}{ev['diffMillion']:,})"


def render_markdown(report):
    lines = []
    meta = report["meta"]
    lines.append("### 시공능력평가액 대조 결과")
    if meta.get("title"):
        bid_ref = f"{meta.get('siteName', '')} {meta.get('bidNo', '')}".strip()
        lines.append(f"- **공고**: {meta['title']}" + (f" ({bid_ref})" if bid_ref else ""))
    if meta.get("basisWon") is not None:
        lines.append(
            f"- **비교 기준 ({meta['basisLabel']})**: {meta['basisWon']:,}원 "
            f"(**{round(meta['basisWon'] / 1_000_000):,} 백만원**)"
        )
    td = meta.get("tradeDetection")
    if td and td.get("trades"):
        src_summary = ", ".join(
            f"{t['sub']} [{t['sourceLabel']}" + (f" · {t['file']}" if t.get("file") else "") + "]"
            for t in td["trades"]
        )
        lines.append(f"- **자동 판별 공종**: {src_summary}")
        for t in td["trades"]:
            lines.append(f"  - 근거 (`{t['matchedKeyword']}`): {t['evidence']}")
        for w in td.get("warnings") or []:
            lines.append(f"  - ⚠ {w}")
    elif meta.get("subs"):
        lines.append(f"- **공종 필터**: {', '.join(meta['subs'])}")
    elif td and td.get("warnings"):
        for w in td["warnings"]:
            lines.append(f"- ⚠ {w}")
    lines.append("")

    for comp in report["companies"]:
        share_tag = f" (지분 {comp['sharePct']:g}%)" if comp["sharePct"] is not None else ""
        lines.append(f"#### {comp['query']}{share_tag}")
        if not comp["rows"]:
            lines.append("- 검색된 시공능력평가액 데이터가 없습니다. (업체명 표기 또는 공종 필터 확인 필요)")
            lines.append("")
            continue
        if comp["matchType"] == "partial":
            lines.append("- ⚠ 정확 일치 업체가 없어 **부분 일치** 결과를 표시합니다.")
        if comp["multiEntityWarning"]:
            lines.append(f"- ⚠ 동일/유사 상호의 서로 다른 업체가 **{comp['distinctEntityCount']}개** 검색되었습니다. 대표자·소재지·등록번호를 반드시 확인하세요.")

        has_share = comp["sharePct"] is not None
        header = "| 대분류 | 공종 | 업체명 | 대표자 | 소재지 | 등록번호 | 평가액(백만원) | 순위 | 단독 판정 |"
        sep = "|---|---|---|---|---|---|---:|---:|---|"
        if has_share:
            header += " 지분 판정 |"
            sep += "---|"
        lines.append(header)
        lines.append(sep)
        for row in comp["rows"]:
            amt_s = f"{row['amtMillion']:,}" if row["amtMillion"] is not None else "-"
            rank_s = f"{row['rank']:,}" if row["rank"] is not None else "-"
            base_cols = (
                f"| {row['cat']} | {row['sub']} | {row['name']} | {row['rep'] or '-'} | "
                f"{row['addr'] or '-'} | {row['reg'] or '-'} | {amt_s} | {rank_s} | {fmt_judge(row['standalone'])} |"
            )
            if has_share:
                base_cols += f" {fmt_judge(row['shareEval'])} |"
            lines.append(base_cols)
        lines.append("")
    return "\n".join(lines).rstrip()


def render_text(report):
    lines = []
    meta = report["meta"]
    lines.append("[시공능력평가액 대조 결과]")
    if meta.get("title"):
        lines.append(f"공고: {meta['title']} ({meta.get('siteName', '')} {meta.get('bidNo', '')})".strip())
    if meta.get("basisWon") is not None:
        lines.append(f"비교 기준({meta['basisLabel']}): {meta['basisWon']:,}원 ({round(meta['basisWon'] / 1_000_000):,} 백만원)")
    td = meta.get("tradeDetection")
    if td and td.get("trades"):
        lines.append("자동 판별 공종: " + ", ".join(f"{t['sub']}({t['sourceLabel']})" for t in td["trades"]))
        for w in td.get("warnings") or []:
            lines.append(f"  ! {w}")
    for comp in report["companies"]:
        share_tag = f" [지분 {comp['sharePct']:g}%]" if comp["sharePct"] is not None else ""
        lines.append(f"\n■ {comp['query']}{share_tag}")
        if not comp["rows"]:
            lines.append("  - 데이터 없음")
            continue
        if comp["multiEntityWarning"]:
            lines.append(f"  ! 주의: 동명/유사 상호 {comp['distinctEntityCount']}개 발견 — 대표자·등록번호 확인 필요")
        for row in comp["rows"]:
            amt_s = f"{row['amtMillion']:,}백만원" if row["amtMillion"] is not None else "-"
            rank_s = f"{row['rank']}위" if row["rank"] is not None else "-"
            line = f"  - [{row['cat']}/{row['sub']}] {row['name']} ({row['rep'] or '-'}, {row['addr'] or '-'}, {row['reg'] or '-'}) : {amt_s} ({rank_s}) | 단독 {fmt_judge(row['standalone'])}"
            if comp["sharePct"] is not None:
                line += f" | 지분 {fmt_judge(row['shareEval'])}"
            lines.append(line)
    return "\n".join(lines)


def main():
    import detect_trade  # noqa: E402

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bid-json", type=Path, help="fetch_bid_result.js 결과 JSON 경로")
    ap.add_argument("--amount", type=float, help="직접 지정 기준금액 (원 단위)")
    ap.add_argument("--amount-m", type=float, help="직접 지정 기준금액 (백만원 단위)")
    ap.add_argument("--basis-label", default=None, help="기준금액 라벨 (기본: 추정금액/예정가격/기준금액)")
    ap.add_argument("--company", action="append", default=[], help="검토 업체명 (지분율 선택: '업체명:60'). 여러 번 지정 가능")
    ap.add_argument("--sub", action="append", default=[], help="공종(대분류/중분류) 부분 일치 필터. 여러 번 지정 가능")
    ap.add_argument("--auto-sub", action="store_true", help="상세공고·붙임파일·공고명에서 공종 자동 판별 (detect_trade.py)")
    ap.add_argument("--notice-text", action="append", default=[], help="입찰공고 상세 화면 텍스트(업종제한 등) — 지정 시 자동 판별 활성")
    ap.add_argument("--notice-file", type=Path, action="append", default=[], help="입찰공고 상세 텍스트/HTML 파일 — 지정 시 자동 판별 활성")
    ap.add_argument("--attachment", type=Path, action="append", default=[], help="공고 붙임파일(PDF/HWPX/HWP/DOCX/TXT) — 지정 시 자동 판별 활성")
    ap.add_argument("--title", default=None, help="공고명 직접 입력 (자동 공종 판별 3순위 추정용)")
    ap.add_argument("--exact", action="store_true", help="정규화 정확 일치 업체만 표시")
    ap.add_argument("--format", choices=["markdown", "text", "json"], default="markdown")
    ap.add_argument("--data", type=Path, default=None, help="normalized.json 경로 (미지정 시 기본 경로 또는 raw/*.csv)")
    args = ap.parse_args()

    meta = {"siteName": None, "bidNo": None, "title": args.title, "basisLabel": "기준금액", "basisWon": None, "subs": list(args.sub), "tradeDetection": None}
    companies_input = list(args.company)
    bid = None

    if args.bid_json:
        if not args.bid_json.exists():
            raise SystemExit(f"오류: bid JSON 파일 없음: {args.bid_json}")
        bid = json.loads(args.bid_json.read_text(encoding="utf-8"))
        if not bid.get("ok"):
            raise SystemExit(f"오류: 실패한 개찰결과 JSON입니다 ({bid.get('error')})")
        meta["siteName"] = bid.get("siteName")
        meta["bidNo"] = f"{bid['bidNo']}-{bid['bidOrd']}" if bid.get("bidOrd") else bid.get("bidNo")
        meta["title"] = bid.get("title") or meta["title"]
        basis = bid.get("basis") or {}
        if basis.get("amount") is not None:
            meta["basisWon"] = round(basis["amount"])
            meta["basisLabel"] = basis.get("label") or "기준금액"
        if not companies_input and bid.get("winner"):
            companies_input.append(bid["winner"])

    if args.amount is not None:
        meta["basisWon"] = round(args.amount)
    elif args.amount_m is not None:
        meta["basisWon"] = round(args.amount_m * 1_000_000)

    if args.basis_label:
        meta["basisLabel"] = args.basis_label

    if not companies_input:
        raise SystemExit("오류: --company로 검토할 업체명을 1개 이상 지정하세요 (또는 winner가 포함된 --bid-json 사용)")

    subs_to_use = list(args.sub)
    should_auto = args.auto_sub or bool(args.notice_text or args.notice_file or args.attachment)
    if not subs_to_use and should_auto:
        notice_texts = list(args.notice_text)
        for nf in args.notice_file:
            txt, _ = detect_trade.extract_file_text(nf)
            if txt:
                notice_texts.append(txt)
        td = detect_trade.detect_trades(
            notice_texts=notice_texts,
            attachments=args.attachment,
            bid_json=bid,
            title=meta["title"],
        )
        meta["tradeDetection"] = td
        if td["recommendedSubs"]:
            subs_to_use = td["recommendedSubs"]
            meta["subs"] = list(subs_to_use)

    records = load_records(data_path=args.data)
    company_reports = []
    for spec in companies_input:
        cname, share_pct = parse_company_spec(spec)
        company_reports.append(
            evaluate_company(records, cname, meta["basisWon"], share_pct=share_pct, subs=subs_to_use, exact_only=args.exact)
        )

    report = {"meta": meta, "companies": company_reports}
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.format == "text":
        print(render_text(report))
    else:
        print(render_markdown(report))


if __name__ == "__main__":
    main()
