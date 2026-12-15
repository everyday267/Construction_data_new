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


def summarize_contract(company_reports, basis_won, contract_type="auto", used_bid_winner=False):
    """단독이행 / 공동수급(JV) 이행방식 판정 및 구성원 전체 요약(공종별 충족 현황·지분 합계 검증·합산 참고)."""
    n = len(company_reports)
    shares = [c["sharePct"] for c in company_reports]
    has_any_share = any(s is not None for s in shares)
    if contract_type == "auto":
        resolved = "jv" if (n > 1 or has_any_share) else "standalone"
    else:
        resolved = contract_type

    warnings = []
    if used_bid_winner:
        warnings.append("개찰결과 대표사/낙찰자 1곳 기준 조회입니다. 공동수급체인 경우 모든 구성원을 --company로 함께 지정하세요.")
    if resolved == "jv":
        if n == 1:
            warnings.append("공동수급(JV)으로 지정되었으나 검토 업체가 1개뿐입니다. 나머지 공동수급체 구성원을 모두 입력하세요.")
        if has_any_share:
            missing_share = [c["query"] for c in company_reports if c["sharePct"] is None]
            if missing_share:
                warnings.append(f"지분율이 입력되지 않은 구성원이 있습니다: {', '.join(missing_share)}")
            else:
                total_share = round(sum(shares), 4)
                if abs(total_share - 100.0) > 0.01:
                    warnings.append(f"입력된 공동수급 지분율 합계가 {total_share:g}%입니다 (100% 여부 확인 필요).")

    # 공종별 구성원 전체 요약 (동명이사가 없는 단일 매칭 기준)
    basis_m = basis_won / 1_000_000 if basis_won is not None else None
    all_subs = []
    for c in company_reports:
        for row in c["rows"]:
            if row["sub"] not in all_subs:
                all_subs.append(row["sub"])

    by_sub = []
    for sub in all_subs:
        member_rows = []
        ambiguous = False
        for c in company_reports:
            sub_rows = [r for r in c["rows"] if r["sub"] == sub]
            if len(sub_rows) > 1:
                ambiguous = True
            member_rows.append((c, sub_rows[0] if len(sub_rows) == 1 else None, len(sub_rows)))
        matched_count = sum(1 for _, r, cnt in member_rows if cnt >= 1)
        standalone_pass = sum(1 for _, r, _ in member_rows if r and r["standalone"] and r["standalone"]["pass"])
        standalone_fail = sum(1 for _, r, _ in member_rows if r and r["standalone"] and not r["standalone"]["pass"])
        share_pass = sum(1 for _, r, _ in member_rows if r and r["shareEval"] and r["shareEval"]["pass"])
        share_fail = sum(1 for _, r, _ in member_rows if r and r["shareEval"] and not r["shareEval"]["pass"])

        # 참고용 합산액: 모든 구성원이 해당 공종에 유일 매칭되었을 때만 산출
        combined = None
        if resolved == "jv" and not ambiguous and all(r is not None and r["amtMillion"] is not None for _, r, _ in member_rows):
            total_amt = sum(r["amtMillion"] for _, r, _ in member_rows)
            combined = {"totalAmtMillion": total_amt}
            if basis_m and basis_m > 0:
                combined["pass"] = total_amt >= basis_m
                combined["ratio"] = round(total_amt / basis_m, 2)
                combined["diffMillion"] = round(total_amt - basis_m)

        by_sub.append({
            "sub": sub,
            "memberCount": n,
            "matchedCount": matched_count,
            "ambiguous": ambiguous,
            "standalonePass": standalone_pass,
            "standaloneFail": standalone_fail,
            "sharePass": share_pass,
            "shareFail": share_fail,
            "combinedReference": combined,
        })

    return {
        "contractType": resolved,
        "contractTypeLabel": "공동수급(JV)" if resolved == "jv" else "단독이행",
        "memberCount": n,
        "totalSharePct": round(sum(s for s in shares if s is not None), 4) if has_any_share else None,
        "bySub": by_sub,
        "warnings": warnings,
    }


def render_markdown(report):
    lines = []
    meta = report["meta"]
    summary = report.get("summary") or {}
    lines.append("### 시공능력평가액 대조 결과")
    if meta.get("title"):
        bid_ref = f"{meta.get('siteName', '')} {meta.get('bidNo', '')}".strip()
        lines.append(f"- **공고**: {meta['title']}" + (f" ({bid_ref})" if bid_ref else ""))
    if summary.get("contractTypeLabel"):
        member_names = ", ".join(
            f"{c['query']}({c['sharePct']:g}%)" if c["sharePct"] is not None else c["query"]
            for c in report["companies"]
        )
        lines.append(f"- **이행방식**: {summary['contractTypeLabel']} ({summary['memberCount']}개사: {member_names})")
    if meta.get("basisWon") is not None:
        lines.append(
            f"- **비교 기준 ({meta['basisLabel']})**: {meta['basisWon']:,}원 "
            f"(**{round(meta['basisWon'] / 1_000_000):,} 백만원**)"
        )
    ev = meta.get("evalIndustry")
    if ev:
        lines.append(
            f"- **평가기준 업종(공고문)**: {', '.join(ev.get('standardSubs') or []) or ev.get('industry')}"
            + (f" — 토목건축공사업 업체는 **{ev['division']}** 평가액 기준" if ev.get("division") else "")
            + (f" [{ev['sourceFile']}]" if ev.get("sourceFile") else "")
        )
        for s_ in (ev.get("targetIndustry") or [])[:2]:
            lines.append(f"  - 원문: {s_}")
        for n_ in ev.get("notes") or []:
            lines.append(f"  - ⚠ {n_}")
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
    for w in summary.get("warnings") or []:
        lines.append(f"- ⚠ {w}")

    # 공동수급(2개사 이상)일 때 공종별 전체 구성원 요약 표시
    if summary.get("contractType") == "jv" and summary.get("bySub"):
        lines.append("")
        lines.append("#### 공동수급 구성원 전체 요약")
        for s in summary["bySub"]:
            parts = [f"매칭 {s['matchedCount']}/{s['memberCount']}개사"]
            if s["standalonePass"] + s["standaloneFail"] > 0:
                parts.append(f"기준금액 단독충족 {s['standalonePass']}/{s['memberCount']}개사")
            if s["sharePass"] + s["shareFail"] > 0:
                parts.append(f"지분금액 충족 {s['sharePass']}/{s['memberCount']}개사")
            if s["combinedReference"]:
                cb = s["combinedReference"]
                c_txt = f"구성원 단순합산(참고) {cb['totalAmtMillion']:,}백만원"
                if "ratio" in cb:
                    c_txt += f" ({'충족' if cb['pass'] else '미달'}, {cb['ratio']:.2f}배)"
                parts.append(c_txt)
            elif s["ambiguous"]:
                parts.append("동명이사 확인 필요로 합산 생략")
            lines.append(f"- **{s['sub']}**: " + " · ".join(parts))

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
    summary = report.get("summary") or {}
    lines.append("[시공능력평가액 대조 결과]")
    if meta.get("title"):
        lines.append(f"공고: {meta['title']} ({meta.get('siteName', '')} {meta.get('bidNo', '')})".strip())
    if summary.get("contractTypeLabel"):
        lines.append(f"이행방식: {summary['contractTypeLabel']} ({summary['memberCount']}개사)")
    if meta.get("basisWon") is not None:
        lines.append(f"비교 기준({meta['basisLabel']}): {meta['basisWon']:,}원 ({round(meta['basisWon'] / 1_000_000):,} 백만원)")
    ev = meta.get("evalIndustry")
    if ev:
        lines.append("평가기준 업종(공고문): " + (", ".join(ev.get("standardSubs") or []) or str(ev.get("industry")))
                     + (f" / 토건 업체는 {ev['division']} 기준" if ev.get("division") else ""))
        for n_ in ev.get("notes") or []:
            lines.append(f"  ! {n_}")
    td = meta.get("tradeDetection")
    if td and td.get("trades"):
        lines.append("자동 판별 공종: " + ", ".join(f"{t['sub']}({t['sourceLabel']})" for t in td["trades"]))
        for w in td.get("warnings") or []:
            lines.append(f"  ! {w}")
    for w in summary.get("warnings") or []:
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
    ap.add_argument("--contract-type", choices=["auto", "standalone", "jv"], default="auto", help="이행방식 표기 (기본: auto — 2개사 이상 또는 지분 지정 시 공동수급)")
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
    used_bid_winner = False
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
            used_bid_winner = True

    if args.amount is not None:
        meta["basisWon"] = round(args.amount)
    elif args.amount_m is not None:
        meta["basisWon"] = round(args.amount_m * 1_000_000)

    if args.basis_label:
        meta["basisLabel"] = args.basis_label

    if not companies_input:
        raise SystemExit("오류: --company로 검토할 업체명을 1개 이상 지정하세요 (공동수급 시 모든 구성원 지정)")

    subs_to_use = list(args.sub)
    should_auto = args.auto_sub or bool(args.notice_text or args.notice_file or args.attachment)
    # 공고문의 평가기준 업종(심사·평가 대상 업종)이 확인됐으면 참가자격 후보보다 우선한다
    ev = (bid or {}).get("evalIndustry") or {}
    if not subs_to_use and should_auto and (ev.get("lookupSubs") or ev.get("standardSubs")):
        subs_to_use = list(ev.get("lookupSubs") or ev["standardSubs"])
        meta["subs"] = list(subs_to_use)
        meta["evalIndustry"] = ev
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

    summary = summarize_contract(
        company_reports,
        meta["basisWon"],
        contract_type=args.contract_type,
        used_bid_winner=used_bid_winner,
    )
    report = {"meta": meta, "summary": summary, "companies": company_reports}
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.format == "text":
        print(render_text(report))
    else:
        print(render_markdown(report))


if __name__ == "__main__":
    main()
