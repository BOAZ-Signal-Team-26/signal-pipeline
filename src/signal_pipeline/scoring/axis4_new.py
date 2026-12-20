"""새 투자설명서 1건의 축 4 채점(연구용, 공식 결과 아님. 이슈 #140).

- 입력: 본문 PDF 1건. 임시 폴더에 복사해 parsing.extract.process_file로 절을 나누고, 축 4 판정 입력(DocInput)을 만든다.
  판정에 쓰는 절 텍스트는 axis4_inputs.TEXT_COND와 같은 규칙으로 고른다(scoring_view)
- 판정: axis4_rules.judge_document와 공식 실행 키워드 자산(sha256 고정). LLM 항목(나2·4.1·4.2)은 이번 판에서 부르지 않아
  판정 불가(LLM_NOT_RUN)로 남는다
- 분포 안의 위치(백분위·잔차)는 10항목이 모두 판정됐을 때만 낸다(12월 20일 PM 결정). 키워드만 돌린 실행은 위치를 내지 않음
- ETF·위험등급·운용사는 인자로 받거나 PDF에서 추정하고, 출처를 함께 적는다. KRX 확인은 없음
- 쓰기: 임시 폴더와 --out 파일(새 파일만)뿐. DB 접속, S3·signal-data 쓰기 없음. 파트 B는 미지원

사용: uv run python -m signal_pipeline.scoring.axis4_new 본문.pdf [--report-name 보고서명] [--etf auto|yes|no]
        [--risk-grade 1-6] [--corp-code 운용사코드] [--out 결과.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from signal_pipeline.common.storage import write_new
from signal_pipeline.extraction.inputs import is_etf
from signal_pipeline.loading.local_load import _section_rows
from signal_pipeline.parsing.extract import parser_version, process_file
from signal_pipeline.parsing.risk_grade import pdf_grade, pdf_head_text
from signal_pipeline.scoring import axis4_reference, axis4_store
from signal_pipeline.scoring.axis4_export import VALUE_TEXT, _quote, section_label
from signal_pipeline.scoring.axis4_rules import (
    MET,
    NOT_APPLICABLE,
    UNMET,
    DocInput,
    Judgment,
    LlmRow,
    SectionRow,
    judge_document,
    validate_keywords,
)

VERSION = "axis4-cli-v0"
OFFICIAL_KEYWORD_SHA = (
    "8ed2af9242509a64b80b2f9592e4bda0290cf8d159f0731277bb095948dbfeae"
)
SCORING_TEXT = {
    2: {"7", "8", "9", "10", "13"},
    5: {"2"},
}  # axis4_inputs.TEXT_COND와 같은 규칙
COVER_HEAD = 300  # ETF 추정에 보는 표지 앞부분 글자 수
JUDGED = {MET, UNMET, NOT_APPLICABLE}
NO_SECTION = "출처 절 없음"


def scoring_text_visible(row: Mapping) -> bool:
    return row["section_kind"] == "other" or row[
        "source_section_no"
    ] in SCORING_TEXT.get(row["part_seq"], set())


def scoring_view(
    rows: Sequence[Mapping],
    llm: Mapping[str, LlmRow],
    *,
    etf_confirmed: bool,
    etf_by_name: bool,
    document_id: int = 0,
) -> DocInput:
    """절 행(전문) → 판정 입력. 판정에 쓰지 않는 절은 공식 실행처럼 텍스트를 비운다."""
    return DocInput(
        document_id=document_id,
        sections=tuple(
            SectionRow(
                section_id=r["section_id"],
                section_seq=r["section_seq"],
                part_seq=r["part_seq"],
                source_section_no=r["source_section_no"],
                section_kind=r["section_kind"],
                section_title=r["section_title"],
                char_start=r["char_start"],
                char_end=r["char_end"],
                extract_status=r["extract_status"],
                section_text=r["section_text"] if scoring_text_visible(r) else None,
            )
            for r in rows
        ),
        llm=llm,
        etf_confirmed=etf_confirmed,
        etf_by_name=etf_by_name,
    )


def parse_pdf(pdf: Path, work: Path) -> tuple[dict, list[dict]]:
    """(추출 기록, 절 행). 추출에 실패하면 절 행은 빈 목록. 절 ID는 이 문서 안에서만 쓰는 section_seq."""
    copy = work / "raw" / "dart" / "LOCAL" / "body_pdf__v1.pdf"
    copy.parent.mkdir(parents=True)
    shutil.copyfile(pdf, copy)
    record = process_file(work, copy, "local", parser_version()).record
    if record["extract_status"] != "EXTRACT_OK":
        return record, []
    structure = json.loads(
        (work / record["structure_manifest_path"]).read_text(encoding="utf-8")
    )
    text = (work / record["canonical_text_path"]).read_text(encoding="utf-8")
    rows = _section_rows(structure, text, "LOCAL", str(copy.relative_to(work)))
    return record, [r | {"section_id": r["section_seq"]} for r in rows]


def estimate_etf(arg: str, report_name: str | None, rows: Sequence[Mapping]) -> dict:
    if arg != "auto":
        return {"value": arg == "yes", "source": "ARG"}
    if report_name:
        return {"value": is_etf(report_name), "source": "REPORT_NAME"}
    cover = next((r["section_text"] or "" for r in rows if r["section_seq"] == 1), "")
    return {"value": is_etf(cover[:COVER_HEAD]), "source": "PDF_ESTIMATE"}


def estimate_grade(arg: int | None, pdf: Path) -> dict:
    if arg is not None:
        return {"value": arg, "reason": None, "source": "ARG"}
    text = pdf_head_text(pdf)
    if text is None:
        return {"value": None, "reason": "PDF_UNREADABLE", "source": "PDF_ESTIMATE"}
    grade, reason = pdf_grade(text)
    return {"value": grade, "reason": reason, "source": "PDF_ESTIMATE"}


def _judgment_json(j: Judgment, by_id: Mapping[int, Mapping]) -> dict:
    return {
        "item": j.item,
        "item_label": axis4_store.ITEM_LABELS[j.item],
        "status": j.status,
        "status_ko": VALUE_TEXT[j.status],
        "reason_code": j.reason_code,
        "notes": j.notes,
        "evidence": [
            {
                "section": section_label(by_id[e["section_id"]]),
                "char_start": e["char_start"],
                "char_end": e["char_end"],
                "quote": _quote(by_id[e["section_id"]], e),
            }
            for e in j.evidence
        ],
        "checked_sections": [section_label(by_id[i]) for i in j.checked_section_ids],
        "matched": list(j.matched),
    }


def group_by_section(
    judgments: Sequence[Judgment], rows: Sequence[Mapping]
) -> list[dict]:
    """판정을 근거 절(없으면 검사한 절) 첫 번째 기준으로 묶는다. 절 순서대로. 숫자 점수는 붙이지 않음."""
    by_id = {r["section_id"]: r for r in rows}
    groups: dict[int | None, list[dict]] = {}
    for j in judgments:
        ids = list(dict.fromkeys(e["section_id"] for e in j.evidence)) or list(
            j.checked_section_ids
        )
        groups.setdefault(ids[0] if ids else None, []).append(_judgment_json(j, by_id))
    order = sorted(
        groups, key=lambda k: (k is None, by_id[k]["section_seq"] if k else 0)
    )
    return [
        {
            "section": section_label(by_id[k]) if k else NO_SECTION,
            "title": by_id[k]["section_title"] if k else None,
            "judgments": groups[k],
        }
        for k in order
    ]


def keywords() -> Mapping:
    raw = axis4_store.read_asset()
    if hashlib.sha256(raw).hexdigest() != OFFICIAL_KEYWORD_SHA:
        raise ValueError("키워드 자산이 기준 실행 때와 달라 기준 분포와 비교할 수 없음")
    return validate_keywords(json.loads(raw.decode("utf-8")))


def placement_for(
    judgments: Sequence[Judgment],
    *,
    llm_ran: bool,
    grade: int | None,
    etf: bool,
    corp_code: str | None,
    ref: axis4_reference.Reference,
) -> tuple[dict | None, str | None]:
    """(위치, 위치를 내지 않은 사유). 10항목이 모두 판정됐을 때만 위치를 낸다."""
    if judgments[0].reason_code == "DOCUMENT_NOT_EXTRACTED":
        return None, "NOT_EXTRACTED"
    if not llm_ran:
        return None, "LLM_NOT_RUN"
    open_items = [j.item for j in judgments if j.status not in JUDGED]
    if open_items:
        return None, f"UNDETERMINED_ITEMS:{','.join(open_items)}"
    met = sum(j.status == MET for j in judgments)
    unmet = sum(j.status == UNMET for j in judgments)
    if met + unmet == 0:
        return None, "ZERO_DENOMINATOR"
    place = axis4_reference.placement(
        met, unmet, grade=grade, is_etf=etf, corp_code=corp_code, ref=ref
    )
    return place, None


def score(
    rows: Sequence[Mapping],
    *,
    etf: dict,
    grade: dict,
    corp_code: str | None,
    llm: Mapping[str, LlmRow],
    llm_ran: bool,
    ref: axis4_reference.Reference,
) -> dict:
    """절 행과 추정값 → 판정·절별 묶음·위치. PDF·파일을 다루지 않는 순수 단계."""
    doc = scoring_view(rows, llm, etf_confirmed=False, etf_by_name=etf["value"])
    judgments = judge_document(doc, keywords())
    place, reason = placement_for(
        judgments,
        llm_ran=llm_ran,
        grade=grade["value"],
        etf=etf["value"],
        corp_code=corp_code,
        ref=ref,
    )
    return {
        "part_a": {
            "counts": {s: sum(j.status == s for j in judgments) for s in VALUE_TEXT},
            "sections": group_by_section(judgments, rows),
        },
        "part_b": {
            "status": "UNSUPPORTED",
            "reason": "축 1·2 계산 코드가 저장소에 없음",
        },
        "placement": place,
        "placement_reason": reason,
    }


def score_pdf(pdf: Path, args: argparse.Namespace) -> dict:
    ref = axis4_reference.load()
    with tempfile.TemporaryDirectory(prefix="axis4-new-") as tmp:
        record, rows = parse_pdf(pdf, Path(tmp))
    etf = estimate_etf(args.etf, args.report_name, rows)
    grade = estimate_grade(args.risk_grade, pdf)
    result = score(
        rows,
        etf=etf,
        grade=grade,
        corp_code=args.corp_code,
        llm={},
        llm_ran=False,
        ref=ref,
    )
    return {
        "tool": "axis4-new-doc",
        "version": VERSION,
        "research_only": True,
        "official": False,
        "input": {
            "pdf_name": pdf.name,
            "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
            "report_name": args.report_name,
            "parser_version": parser_version(),
            "keyword_asset_sha256": OFFICIAL_KEYWORD_SHA,
            "rule_version": axis4_store.RULE_VERSION,
            "reference": ref.meta["score_run_id"],
        },
        "extraction": {
            "status": record["extract_status"],
            "reason": record.get("error_reason"),
            "sections": len(rows),
        },
        "estimates": {
            "etf": etf,
            "risk_grade": grade,
            "manager": {
                "corp_code": args.corp_code,
                "source": "ARG" if args.corp_code else "UNKNOWN",
                "in_reference": args.corp_code in ref.managers,
            },
            "krx_confirmed": None,
        },
        "llm": {"enabled": False},
    } | result


def _inside(path: Path, root: str | None) -> bool:
    return bool(root) and path.resolve().is_relative_to(Path(root).resolve())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--report-name")
    ap.add_argument("--etf", choices=("auto", "yes", "no"), default="auto")
    ap.add_argument("--risk-grade", type=int, choices=range(1, 7))
    ap.add_argument("--corp-code")
    ap.add_argument("--out", type=Path, help="결과 JSON(새 파일만). 없으면 표준 출력")
    args = ap.parse_args()
    if not args.pdf.is_file():
        print(f"PDF가 없음: {args.pdf}", file=sys.stderr)
        return 2
    if args.out and _inside(args.out, os.environ.get("RAW_ROOT")):
        print("--out은 signal-data(RAW_ROOT) 밖이어야 함", file=sys.stderr)
        return 2
    try:
        result = score_pdf(args.pdf, args)
    except ValueError as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2
    text = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    if args.out:
        write_new(args.out, text.encode("utf-8"))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
