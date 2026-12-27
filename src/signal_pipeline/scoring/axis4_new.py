"""새 투자설명서 1건의 축 4 채점(연구용, 공식 결과 아님. 이슈 #140).

- 입력: 본문 PDF 1건. 임시 폴더에 복사해 parsing.extract.process_file로 절을 나누고, 축 4 판정 입력(DocInput)을 만든다.
  판정에 쓰는 절 텍스트는 axis4_inputs.TEXT_COND와 같은 규칙으로 고른다(scoring_view)
- 판정: axis4_rules.judge_document와 공식 실행 키워드 자산(sha256 고정). LLM 항목(나2·4.1·4.2)은 --with-llm일 때만
  4필드를 불러 판정하고(axis4_llm), 아니면 판정 불가(LLM_NOT_RUN)로 남는다
- 분포 안의 위치(백분위·잔차)는 10항목이 모두 판정됐을 때만 낸다(12월 20일 PM 결정). 키워드만 돌린 실행은 위치를 내지 않음
- ETF·위험등급·운용사는 인자로 받거나 PDF에서 추정하고, 출처를 함께 적는다. KRX 확인은 없음
- 쓰기: 임시 폴더와 --out 파일(새 파일만)뿐. DB 접속, S3·signal-data 쓰기 없음. 파트 B는 미지원

사용: uv run python -m signal_pipeline.scoring.axis4_new 본문.pdf [--report-name 보고서명] [--etf auto|yes|no]
        [--risk-grade 1-6] [--corp-code 운용사코드] [--out 결과.json] [--with-llm --budget-usd 0.1 [--save-raw 폴더]]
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
from signal_pipeline.parsing import fee_table
from signal_pipeline.parsing.extract import parser_version, process_file
from signal_pipeline.parsing.risk_grade import pdf_grade, pdf_head_text
from signal_pipeline.scoring import axis4_llm, axis4_reference, axis4_store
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
# ETF 추정에 보는 표지 앞부분 글자 수. 공식 실행 PDF 502건 실측(12월 20일): ETF 101건의 「상장지수」 첫 위치 50~668자,
# 비ETF는 가장 이른 것이 5,919자. 800~2,000자에서 101건 모두 맞고 오탐 0건이라 양쪽 여유가 있는 1,500자
COVER_HEAD = 1500
JUDGED = {MET, UNMET, NOT_APPLICABLE}
LOCAL_PDF = "raw/dart/LOCAL/body_pdf__v1.pdf"  # 임시 폴더 안 복사 위치(일괄 처리와 같은 경로 형식)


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
    copy = work / LOCAL_PDF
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
                "section_seq": by_id[e["section_id"]]["section_seq"],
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


def status_counts(judgments: Sequence[Judgment]) -> dict[str, int]:
    return {s: sum(j.status == s for j in judgments) for s in VALUE_TEXT}


def group_by_section(
    judgments: Sequence[Judgment], rows: Sequence[Mapping]
) -> list[dict]:
    """판정을 점검표 출처 절(항목마다 고정)로 묶는다. 점검표 항목 순서대로. 숫자 점수는 붙이지 않음.

    근거 문장이 나온 절은 판정의 evidence에 남는다. counts로 「3개 중 1개 없음」을 표시한다.
    """
    by_id = {r["section_id"]: r for r in rows}
    groups: dict[str, list[Judgment]] = {}
    for j in judgments:
        groups.setdefault(axis4_store.ITEM_SECTIONS[j.item], []).append(j)
    return [
        {
            "section": section,
            "counts": status_counts(group),
            "judgments": [_judgment_json(j, by_id) for j in group],
        }
        for section, group in groups.items()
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
    llm_stopped: bool = False,
    grade: int | None,
    etf: bool,
    corp_code: str | None,
    ref: axis4_reference.Reference,
) -> tuple[dict | None, str | None]:
    """(위치, 위치를 내지 않은 사유). 10항목이 모두 판정됐을 때만 위치를 낸다."""
    if judgments[0].reason_code == "DOCUMENT_NOT_EXTRACTED":
        return None, "NOT_EXTRACTED"
    if llm_stopped:
        return None, "LLM_BUDGET_STOPPED"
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
    llm_stopped: bool = False,
    ref: axis4_reference.Reference,
) -> dict:
    """절 행과 추정값 → 판정·절별 묶음·위치. PDF·파일을 다루지 않는 순수 단계."""
    doc = scoring_view(rows, llm, etf_confirmed=False, etf_by_name=etf["value"])
    judgments = judge_document(doc, keywords())
    place, reason = placement_for(
        judgments,
        llm_ran=llm_ran,
        llm_stopped=llm_stopped,
        grade=grade["value"],
        etf=etf["value"],
        corp_code=corp_code,
        ref=ref,
    )
    return {
        "part_a": {
            "counts": status_counts(judgments),
            "sections": group_by_section(judgments, rows),
        },
        "part_b": {
            "status": "UNSUPPORTED",
            "reason": "이 명령은 축 4만 채점함. 축 1·2까지 함께 내려면 scoring.new_doc을 씀",
        },
        "placement": place,
        "placement_reason": reason,
    }


def _run_llm(
    rows: list[dict],
    work: Path,
    pdf_sha: str,
    etf: bool,
    args: argparse.Namespace,
    client,
    ctx=None,
) -> tuple[dict, dict]:
    """임시 폴더 안에서 수수료 표 정리본을 만들고 LLM 4필드를 부른다. 반환: (필드별 선택 행, llm 보고)."""
    if parser_version() != fee_table.SECTION_PARSER_VERSION:
        raise ValueError(
            f"파서 버전 {parser_version()}이 수수료 표 기준 {fee_table.SECTION_PARSER_VERSION}과 다름"
        )
    ctx = ctx or axis4_llm.make_context(work, args.budget_usd, client)
    fee = axis4_llm.fee_table_for(rows, work, LOCAL_PDF, pdf_sha, args.report_name)
    fis = axis4_llm.field_inputs(
        rows, etf=etf, fee=fee, raw_sha=pdf_sha, parser=parser_version()
    )
    llm, summary = axis4_llm.run_llm(ctx, fis, getattr(args, "save_raw", None))
    return llm, axis4_llm.report(ctx, summary) | {"fee_table": fee is not None}


def llm_state(requested: bool, has_rows: bool, report: Mapping) -> str:
    """LLM 단계가 어떻게 끝났는지. 판정 불가 항목의 이유를 화면에서 구분하는 데 쓴다."""
    if not requested:
        return "NOT_REQUESTED"
    if not has_rows:
        return "SKIPPED_NO_SECTIONS"
    if report.get("stop_reason"):
        return "BUDGET_STOPPED"
    failed = {
        f["reason_code"] for f in report["fields"].values() if f["status"] == "FAILED"
    }
    if "CALL_FAILED" in failed:
        return "CALL_FAILED"
    return "PARTIAL" if failed else "COMPLETED"


def llm_step(
    rows: list[dict],
    work: Path,
    pdf_sha: str,
    args: argparse.Namespace,
    client=None,
    ctx=None,
) -> tuple[dict, dict]:
    """(필드별 선택 행, llm 보고). args.with_llm이 아니거나 절이 없으면 부르지 않는다."""
    requested = getattr(args, "with_llm", False)
    llm, report = {}, {"enabled": False, "fields": {}}
    if requested and rows:
        etf = estimate_etf(args.etf, args.report_name, rows)["value"]
        llm, report = _run_llm(rows, work, pdf_sha, etf, args, client, ctx)
    return llm, report | {"state": llm_state(requested, bool(rows), report)}


def score_pdf(pdf: Path, args: argparse.Namespace, client=None, ctx=None) -> dict:
    """PDF 1건을 추출해 축 4만 채점한다. args.with_llm이면 LLM 4필드를 부른다.

    client는 시험용 주입. ctx를 주면 여러 문서가 비용 상한 하나를 함께 쓴다(axis4_replay fresh).
    """
    pdf_sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="axis4-new-") as tmp:
        record, rows = parse_pdf(pdf, Path(tmp))
        llm, report = llm_step(rows, Path(tmp), pdf_sha, args, client, ctx)
    return score_extracted(pdf, pdf_sha, record, rows, args, llm, report)


def score_extracted(
    pdf: Path,
    pdf_sha: str,
    record: Mapping,
    rows: list[dict],
    args: argparse.Namespace,
    llm: Mapping[str, LlmRow],
    llm_report: dict,
) -> dict:
    """추출 결과(parse_pdf)와 LLM 결과(llm_step)로 축 4를 채점한다. LLM은 부르지 않는다."""
    ref = axis4_reference.load()
    etf = estimate_etf(args.etf, args.report_name, rows)
    grade = estimate_grade(args.risk_grade, pdf)
    result = score(
        rows,
        etf=etf,
        grade=grade,
        corp_code=args.corp_code,
        llm=llm,
        llm_ran=llm_report["enabled"] and not llm_report.get("stop_reason"),
        llm_stopped=bool(llm_report.get("stop_reason")),
        ref=ref,
    )
    return {
        "tool": "axis4-new-doc",
        "version": VERSION,
        "research_only": True,
        "official": False,
        "input": {
            "pdf_name": pdf.name,
            "pdf_sha256": pdf_sha,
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
        "llm": llm_report,
    } | result


def _inside(path: Path, root: str | None) -> bool:
    return bool(root) and path.resolve().is_relative_to(Path(root).resolve())


def add_arguments(ap: argparse.ArgumentParser) -> None:
    """PDF 1건을 채점하는 명령의 공통 인자(axis4_new, new_doc)."""
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--report-name")
    ap.add_argument("--etf", choices=("auto", "yes", "no"), default="auto")
    ap.add_argument("--risk-grade", type=int, choices=range(1, 7))
    ap.add_argument("--corp-code")
    ap.add_argument("--out", type=Path, help="결과 JSON(새 파일만). 없으면 표준 출력")
    ap.add_argument(
        "--with-llm",
        action="store_true",
        help="LLM 3항목(나2·4.1·4.2)용 4필드 호출(비용 발생)",
    )
    ap.add_argument(
        "--budget-usd",
        type=float,
        help="--with-llm 비용 상한(USD). 넘을 호출은 보내지 않음",
    )
    ap.add_argument(
        "--save-raw",
        type=Path,
        help="--with-llm 응답 원문 저장 폴더(진단용, 새 폴더나 빈 폴더)",
    )


def check_arguments(args: argparse.Namespace) -> None:
    """채점(유료 호출) 전에 막아야 할 입력이면 ValueError."""
    if not args.pdf.is_file():
        raise ValueError(f"PDF가 없음: {args.pdf}")
    root = os.environ.get("RAW_ROOT")
    if any(p and _inside(p, root) for p in (args.out, args.save_raw)):
        raise ValueError("--out·--save-raw는 signal-data(RAW_ROOT) 밖이어야 함")
    if args.out and args.out.exists():
        raise ValueError(f"--out 파일이 이미 있음: {args.out}")
    if args.with_llm:
        axis4_llm.check_budget(args.budget_usd)
        axis4_llm.check_raw_dir(args.save_raw)


def write_result(result: dict, out: Path | None) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    if out:
        write_new(out, text.encode("utf-8"))
    else:
        sys.stdout.write(text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_arguments(ap)
    args = ap.parse_args()
    try:
        check_arguments(args)
        result = score_pdf(args.pdf, args)
    except (ValueError, RuntimeError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2
    write_result(result, args.out)
    return 1 if result["llm"].get("stop_reason") else 0


if __name__ == "__main__":
    sys.exit(main())
