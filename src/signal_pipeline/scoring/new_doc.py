"""새 투자설명서 PDF 1건 → 설명의무(축 4)와 읽기 난이도(축 1·2) 결과를 JSON 하나로(연구용, 이슈 #145).

- PDF는 한 번만 추출하고 두 채점이 같은 추출 결과를 쓴다. 두 결과를 합산하지 않는다
- 한쪽 채점이 실패해도 다른 쪽 결과는 낸다. 실패한 쪽은 state와 reason_code로 알린다
- 단계가 바뀔 때마다 on_step(단계)를 부른다. 실패해도 STEPS를 순서대로 한 번씩 모두 부른다
- 쓰기: 임시 폴더와 --out 파일(새 파일만)뿐. DB·S3·signal-data에 쓰지 않음

사용: uv run python -m signal_pipeline.scoring.new_doc 본문.pdf --terms <700선 단어목록 CSV> \\
        --kiwi-dict <Kiwi 등록 단어 파일> [--out 결과.json] [--with-llm --budget-usd 0.1] [axis4_new의 다른 인자]
종료 코드: 0 = 두 채점이 끝까지 실행됨, 1 = 일부만 실행됨(결과는 나옴), 2 = 입력 오류, 3 = 쪽수 초과(--max-pages)
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

import pdfplumber

from signal_pipeline.extraction.bedrock import BedrockClient
from signal_pipeline.scoring import (
    axis4_llm,
    axis4_new,
    axis12,
    axis12_new,
    axis12_reference,
)

log = logging.getLogger(__name__)

VERSION = "new-doc-v0"
STEPS = {
    "READ_PDF": "PDF 읽기",
    "READING": "읽기 난이도 계산",
    "DISCLOSURE": "설명의무 확인",
    "FINISH": "결과 정리",
}
LLM_TIMEOUT = 60.0  # 호출 1회 제한 시간(초). 화면에서 기다리는 사람이 있어 일괄 처리(300초)보다 짧게 둔다

COMPLETED = "COMPLETED"
NOT_RUN = "NOT_RUN"
FAILED = "FAILED"
EXIT_TOO_MANY_PAGES = 3
NOT_EXTRACTED = "DOCUMENT_NOT_EXTRACTED"  # axis4_rules와 같은 사유 코드


def _extract(pdf: Path, work: Path) -> tuple[Mapping, list[dict]]:
    try:
        return axis4_new.parse_pdf(pdf, work)
    except Exception as error:
        log.exception("PDF 추출 실패")
        return {
            "extract_status": "EXTRACT_ERROR",
            "error_reason": type(error).__name__,
        }, []


# ---- 읽기 난이도 ----


def _no_reading(state: str, reason: str) -> dict:
    return {
        "state": state,
        "reason_code": reason,
        "metrics": axis12_new.undetermined_metrics(reason),
        "note": None,
        "sections": [],
        "fix_locations": {"long_sentences": [], "unexplained_terms": []},
        "reference": None,
    }


def _reading(work: Path, record: Mapping, args: argparse.Namespace) -> dict:
    if record["extract_status"] != "EXTRACT_OK":
        return _no_reading(NOT_RUN, NOT_EXTRACTED)
    if not (args.terms and args.kiwi_dict):
        return _no_reading(NOT_RUN, "TERMS_NOT_PROVIDED")
    try:
        axis12.check_sha256(args.terms, axis12.TERMS_SHA256)
        axis12.check_sha256(args.kiwi_dict, axis12.KIWI_DICT_SHA256)
    except (OSError, ValueError) as error:
        # 사전이 다르면 문장 나누기도 달라질 수 있어 문장 길이까지 내지 않는다
        log.exception("700선 파일을 쓸 수 없음")
        unreadable = isinstance(error, OSError)
        return _no_reading(
            FAILED, "TERMS_UNREADABLE" if unreadable else "TERMS_MISMATCH"
        )
    try:
        an = axis12.load_analyzer(args.terms, args.kiwi_dict)
        ref = axis12_reference.load()
        folder = (work / record["structure_manifest_path"]).parent
        text, structure = axis12.read_document(folder)
        result = axis12_new.read_document(text, structure, an, ref)
    except Exception as error:
        log.exception("읽기 난이도 계산 실패")
        return _no_reading(FAILED, type(error).__name__)
    return {
        "state": COMPLETED,
        "reason_code": None,
        **result,
        "reference": {
            "version": ref.meta["version"],
            "sha256": axis12_reference.PACKAGED_SHA256,
            "n": ref.n,
        },
    }


# ---- 설명의무 ----


def _llm(
    work: Path, pdf_sha: str, rows: list[dict], args: argparse.Namespace, client
) -> tuple[dict, dict]:
    """axis4_new.llm_step 결과. 오류가 나면 빈 결과와 그때까지의 비용을 돌려줘 키워드 7항목은 채점하게 한다."""
    if not (args.with_llm and rows):
        return axis4_new.llm_step(rows, work, pdf_sha, args)
    own = ctx = None
    try:
        if client is None:
            client = own = BedrockClient(
                axis4_llm.MODEL, timeout=LLM_TIMEOUT, max_retries=0
            )
        ctx = axis4_llm.make_context(work, args.budget_usd, client)
        return axis4_new.llm_step(rows, work, pdf_sha, args, ctx=ctx)
    except Exception as error:
        log.exception("LLM 단계 실패. 키워드 항목만 채점함")
        # 응답을 받지 못한 호출도 청구될 수 있어 잡아 둔 예상 비용까지 더한다
        cost = round(ctx.cost + ctx.reserved, 6) if ctx else 0.0
        return {}, {
            "enabled": False,
            "state": "CALL_FAILED",
            "error": type(error).__name__,
            "cost_usd": cost,
            "fields": {},
        }
    finally:
        if own:
            own.close()


def _disclosure_part(run: Callable[[], dict]) -> tuple[dict, dict]:
    """(설명의무 결과, 그 밖에 함께 남길 값)."""
    try:
        out = run()
    except Exception as error:
        log.exception("설명의무 채점 실패")
        return {
            "state": FAILED,
            "reason_code": type(error).__name__,
            "counts": None,
            "sections": [],
            "placement": None,
            "placement_reason": None,
        }, {"input": {}, "estimates": None}
    extracted = out["placement_reason"] != "NOT_EXTRACTED"
    return {
        "state": COMPLETED if extracted else NOT_RUN,
        "reason_code": None if extracted else NOT_EXTRACTED,
        **out["part_a"],
        "placement": out["placement"],
        "placement_reason": out["placement_reason"],
    }, {k: out[k] for k in ("input", "estimates")}


# ---- 연결 ----


def score_document(
    pdf: Path,
    args: argparse.Namespace,
    *,
    client=None,
    on_step: Callable[[str], None] = lambda step: None,
) -> dict:
    """PDF 1건의 결과. args는 add_arguments의 인자, client는 LLM 시험용 주입."""
    pdf_sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="new-doc-") as tmp:
        work = Path(tmp)
        on_step("READ_PDF")
        record, rows = _extract(pdf, work)
        on_step("READING")
        reading = _reading(work, record, args)
        on_step("DISCLOSURE")
        llm, llm_report = _llm(work, pdf_sha, rows, args, client)
        disclosure, rest = _disclosure_part(
            lambda: axis4_new.score_extracted(
                pdf, pdf_sha, record, rows, args, llm, llm_report
            )
        )
    on_step("FINISH")
    return {
        "tool": "new-doc",
        "version": VERSION,
        "research_only": True,
        "official": False,
        "input": rest["input"] | {"pdf_name": pdf.name, "pdf_sha256": pdf_sha},
        "extraction": {
            "status": record["extract_status"],
            "reason": record.get("error_reason"),
            "sections": len(rows),
        },
        "estimates": rest["estimates"],
        "disclosure": disclosure,
        "llm": llm_report,
        "reading": reading,
    }


def finished(result: Mapping) -> bool:
    """두 채점과, 켰다면 LLM까지 끝까지 실행됐는지."""
    return (
        result["disclosure"]["state"] == COMPLETED
        and result["reading"]["state"] == COMPLETED
        and result["llm"]["state"] in ("NOT_REQUESTED", "COMPLETED")
    )


def page_count(pdf: Path) -> int | None:
    """쪽수. 읽을 수 없는 PDF면 None(추출 단계에서 실패 사유가 나온다)."""
    try:
        with pdfplumber.open(pdf) as doc:
            return len(doc.pages)
    except Exception:
        log.exception("쪽수를 셀 수 없음")
        return None


def add_arguments(ap: argparse.ArgumentParser) -> None:
    axis4_new.add_arguments(ap)
    ap.add_argument(
        "--terms",
        type=Path,
        help="700선 단어목록 CSV. 없으면 읽기 난이도를 계산하지 않음",
    )
    ap.add_argument("--kiwi-dict", type=Path, help="700선 Kiwi 등록 단어 파일")
    ap.add_argument("--max-pages", type=int, help="쪽수가 이보다 많으면 채점하지 않음")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_arguments(ap)
    args = ap.parse_args()
    try:
        axis4_new.check_arguments(args)
        if bool(args.terms) != bool(args.kiwi_dict):
            raise ValueError("--terms와 --kiwi-dict는 함께 지정해야 함")
    except ValueError as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2
    pages = page_count(args.pdf) if args.max_pages else None
    if pages and pages > args.max_pages:
        print(f"오류: {pages}쪽(상한 {args.max_pages}쪽)", file=sys.stderr)
        return EXIT_TOO_MANY_PAGES
    result = score_document(
        args.pdf, args, on_step=lambda s: print(STEPS[s], file=sys.stderr, flush=True)
    )
    axis4_new.write_result(result, args.out)
    return 0 if finished(result) else 1


if __name__ == "__main__":
    sys.exit(main())
