"""투자설명서의 투자위험등급(1~6)을 읽어 문서 단위 CSV로 낸다(이슈 #93, 출처 변경 이슈 #132).

- 출처: OPEN DART 표지 XML(cover_xml). 표지 XML이 없거나, 등급 표기가 없거나, 서로 다른 등급이 둘 이상이면
  본문 PDF 1~2쪽. 정정본 표지 XML에는 정정 전 등급이 함께 적혀 있어 등급이 둘 이상으로 읽힌다(12월 11일 주영 결정).
  DART 공개 뷰어 표지(cover_html)는 AWS에서 받을 수 없어 쓰지 않는다(이슈 #132)
- 본문 PDF에서 「n등급[명칭]」 표기가 없으면 「n등급으로 분류」 문장을 읽는다. 등급 상자가 그림인 PDF가 있다
- 표기: 「2등급[높은 위험]」, 「1등급(매우 위험)」. 공백·&nbsp; 변형 허용. 1등급이 가장 위험
- 표지에 서로 다른 등급이 둘 이상이면 고르지 않고 MULTIPLE_GRADES(docs/data-model.md 「충돌 시 임의 선택 금지」)
- 외국 엄브렐러 펀드의 「하위펀드별 위험등급 참조」는 UMBRELLA_SUBFUND_GRADES(비교 집단 제외 규칙 대상)
- fund_group.representative_risk_grade 적재는 매칭 단계(fund_key)가 생긴 뒤. 지금은 문서 단위 파일만 냄(11월 24일 PM 결정)

사용: DATABASE_URL=... uv run python -m signal_pipeline.parsing.risk_grade ../signal-data
출력: {data_root}/exports/risk_grade/prospectus_cover__{YYYYMMDD}.csv (UTF-8 BOM, 새 파일만 씀)
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pdfplumber
import psycopg

from signal_pipeline.collectors.dart import cover_text
from signal_pipeline.common.storage import write_new
from signal_pipeline.parsing.pdf_layout import is_invisible

KST = timezone(timedelta(hours=9))
GRADE = re.compile(r"(?<!\d)([1-6])\s*등급\s*[\[(（]")
TAG = re.compile(r"<[^>]+>")
UMBRELLA = re.compile(r"하위\s*펀드\s*별\s*위험\s*등급")
# 표지의 「…감안하여 2등급으로 분류하였습니다」. 등급 상자가 그림인 PDF에서 쓴다
CLASSIFIED = re.compile(r"(?<!\d)([1-6])\s*등급\s*으로\s*분류")
FALLBACK_REASONS = ("NO_GRADE_TEXT", "MULTIPLE_GRADES")
COLUMNS = ("document_id", "접수번호", "위험등급", "결측사유", "근거원본")
PDF_PAGES = 2  # 본문 PDF에서 등급을 찾는 앞쪽 쪽수. 등급은 표지 쪽(1~2쪽)에 있다

LATEST_RAW = """
LEFT JOIN LATERAL (
  SELECT storage_path FROM raw.raw_object
  WHERE document_id = d.document_id AND file_role = '{role}' AND collect_status = 'success'
  ORDER BY version_seq DESC LIMIT 1
) {alias} ON true"""
DOCS_SQL = f"""
SELECT d.document_id, d.rcept_no, x.storage_path, p.storage_path
FROM raw.document d{LATEST_RAW.format(role="cover_xml", alias="x")}{LATEST_RAW.format(role="body_pdf", alias="p")}
WHERE d.document_type = '투자설명서'
ORDER BY d.document_id
"""


def cover_grade(page: str) -> tuple[int | None, str | None]:
    """(등급, None) 또는 (None, 결측 사유)."""
    text = html.unescape(TAG.sub(" ", page))
    # 하위펀드별 등급 안내가 있으면 특정 하위펀드의 등급을 문서 등급으로 쓰지 않음
    if UMBRELLA.search(text):
        return None, "UMBRELLA_SUBFUND_GRADES"
    grades = set(GRADE.findall(text))
    if len(grades) == 1:
        return int(grades.pop()), None
    if grades:
        return None, "MULTIPLE_GRADES"
    return None, "NO_GRADE_TEXT"


def pdf_grade(text: str) -> tuple[int | None, str | None]:
    grade, reason = cover_grade(text)
    if reason != "NO_GRADE_TEXT":
        return grade, reason
    grades = set(CLASSIFIED.findall(text))
    if len(grades) == 1:
        return int(grades.pop()), None
    return None, "MULTIPLE_GRADES" if grades else "NO_GRADE_TEXT"


def pdf_head_text(path: Path) -> str | None:
    """본문 PDF 앞 2쪽의 보이는 글자. 읽지 못하면 None."""
    try:
        with pdfplumber.open(path) as pdf:
            return "\n".join(
                page.filter(lambda o: not is_invisible(o)).extract_text() or ""
                for page in pdf.pages[:PDF_PAGES]
            )
    except Exception:  # noqa: BLE001 — 깨진 PDF는 결측 사유로 남기고 다음 문서로
        return None


def document_grade(
    data_root: Path, cover_path: str | None, pdf_path: str | None
) -> tuple[int | None, str | None, str]:
    """(등급, 결측 사유, 근거 원본 경로). 표지 XML을 먼저 보고, 등급이 없거나 여럿일 때만 본문 PDF를 본다.

    본문 PDF에서도 정하지 못하면 표지 XML의 사유를 남긴다. 둘 다 없으면 NO_COVER.
    """
    grade, reason, used = None, "NO_COVER", ""
    if cover_path is not None:
        text = cover_text((data_root / cover_path).read_bytes())
        grade, reason = cover_grade(text)
        used = cover_path
        if reason not in FALLBACK_REASONS:
            return grade, reason, used
    if pdf_path is not None:
        text = pdf_head_text(data_root / pdf_path)
        if text is None:
            return None, reason if cover_path else "PDF_UNREADABLE", used
        pdf_result = pdf_grade(text)
        if pdf_result[1] != "NO_GRADE_TEXT" or cover_path is None:
            return *pdf_result, pdf_path
    return grade, reason, used


def build_rows(conn, data_root: Path) -> list[tuple]:
    rows = []
    for document_id, rcept_no, cover, pdf in conn.execute(DOCS_SQL).fetchall():
        grade, reason, used = document_grade(data_root, cover, pdf)
        rows.append((document_id, rcept_no, grade or "", reason or "", used))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("data_root", type=Path)
    args = ap.parse_args()
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL 환경 변수가 필요하다", file=sys.stderr)
        return 2
    with psycopg.connect(url) as conn:
        rows = build_rows(conn, args.data_root)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    today = datetime.now(UTC).astimezone(KST).date()
    rel = f"exports/risk_grade/prospectus_cover__{today:%Y%m%d}.csv"
    write_new(args.data_root / rel, buf.getvalue().encode("utf-8-sig"))
    graded = Counter(r[2] for r in rows if r[2] != "")
    missing = Counter(r[3] for r in rows if r[3])
    print(
        f"{rel}: 문서 {len(rows)}, 등급 있음 {sum(graded.values())} {dict(sorted(graded.items()))}"
    )
    print(f"결측 {sum(missing.values())} {dict(missing)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
