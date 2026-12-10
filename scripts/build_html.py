#!/usr/bin/env python3
"""data/normalized.json + scripts/search_template.html → 조회기 HTML 생성.

사용법:
    python scripts/build_html.py --year 2026
    python scripts/build_html.py --year 2026 --out "(2026) 건설업시공능력평가 조회_v5.html"

--out 생략 시 파일명은 "(<year>) 건설업시공능력평가 조회_v5.html" (탭 제목과 동일).

사전 조건: scripts/normalize.py 실행으로 data/normalized.json이 생성되어 있어야 한다.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "scripts" / "search_template.html"
DATA = ROOT / "data" / "normalized.json"


def pack_records(records):
    """반복 객체 키를 제거해 HTML 내장 용량을 절반 가까이 줄인다."""
    cats, cat_idx = [], {}
    subs, sub_idx = [], {}
    has_bizno = any(r.get("bizno") for r in records)
    rows = []
    for r in records:
        c = r.get("cat") or ""
        s = r.get("sub") or ""
        if c not in cat_idx:
            cat_idx[c] = len(cats)
            cats.append(c)
        if s not in sub_idx:
            sub_idx[s] = len(subs)
            subs.append(s)
        row = [
            cat_idx[c],
            sub_idx[s],
            r.get("rank"),
            r.get("name") or "",
            r.get("rep") or "",
            r.get("addr") or "",
            r.get("reg") or "",
            r.get("amt"),
        ]
        if has_bizno:
            row.append(r.get("bizno") or "")
        rows.append(row)
    return {"cats": cats, "subs": subs, "hasBizno": has_bizno, "rows": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--year", required=True, help="공시 기준연도 (예: 2026)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_name = args.out or f"({args.year}) 건설업시공능력평가 조회_v5.html"

    if not DATA.exists():
        raise SystemExit("오류: data/normalized.json 없음 — 먼저 scripts/normalize.py를 실행하세요")

    records = json.loads(DATA.read_text(encoding="utf-8"))
    packed = pack_records(records)
    # </script> 문자열이 내장 JSON에 있을 경우 HTML 파서 깨짐 방지
    data_js = json.dumps(packed, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html = TEMPLATE.read_text(encoding="utf-8")
    assert "__DATA__" in html and "__YEAR__" in html
    html = html.replace("__DATA__", data_js).replace("__YEAR__", str(args.year))

    out = ROOT / out_name
    out.write_text(html, encoding="utf-8")
    has_bizno = sum(1 for r in records if r.get("bizno"))
    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"✔ {out.name} 생성 — {len(records):,}건 내장 ({size_mb:.1f} MB), 사업자번호 컬럼 {'표시' if has_bizno else '숨김'} ({has_bizno:,}건)")


if __name__ == "__main__":
    main()
