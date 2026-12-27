"""새 문서 1건의 LLM 4필드 추출(연구용, 이슈 #140). DB 없이 extraction 모듈의 입력 조립·변환·중복 제거를 그대로 쓴다.

- 입력: 임시 폴더의 절 행 전문(판정용으로 비우지 않은 것). 요약정보·제2부 11절도 들어간다
- 수수료 표 정리본: 일괄 처리와 같은 parsing.fee_table.build_result로 임시 폴더에 만들고 fee_input.read로 읽는다
- 호출: Bedrock Nova 2 Lite(Global 교차 리전 경로). 클라이언트 재시도는 0회로 두고, 호출마다 예상 비용을 먼저 잡아
  비용 상한을 넘을 호출은 보내지 않는다(extraction.run.Context.reserve). 응답에 토큰 수가 없으면 예상치로 계산한다
- 필드마다 최대 MAX_ATTEMPTS회, 선택은 마지막 비FAILED 시도(없으면 마지막 시도), 그다음 dedupe_document
- 쓰기: 임시 폴더(프롬프트 복사본·수수료 표 정리본)뿐. DB·signal-data에 쓰지 않음
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path

from signal_pipeline.common.storage import write_new
from signal_pipeline.extraction import fee_input
from signal_pipeline.extraction.bedrock import MODELS, REGION, BedrockClient
from signal_pipeline.extraction.convert import convert, dedupe_document, result_status
from signal_pipeline.extraction.inputs import FIELDS, FieldInput, assemble_field_input
from signal_pipeline.extraction.run import (
    EST_TOKENS_PER_CHAR,
    MAX_ATTEMPTS,
    NO_INPUT,
    Context,
)
from signal_pipeline.extraction.store import install_prompts
from signal_pipeline.parsing import fee_table
from signal_pipeline.scoring.axis4_rules import LlmRow

MODEL = MODELS["lite"]
ROUTE = "global cross-region"
FEE_SECTION = (2, "13")


def check_budget(budget_usd: float | None) -> float:
    if budget_usd is None or not math.isfinite(budget_usd) or budget_usd <= 0:
        raise ValueError("--with-llm에는 0보다 큰 --budget-usd가 필요함")
    return budget_usd


def _under_file(path: Path) -> bool:
    """상위 경로에 일반 파일이 있어 폴더를 만들 수 없는지."""
    return any(p.exists() and not p.is_dir() for p in path.resolve().parents)


def check_raw_dir(path: Path | None) -> None:
    """응답 원문 폴더가 비었거나 아직 없어야 통과. 비용을 쓴 뒤 write_new에서 멈추지 않게 호출 전에 부른다."""
    if path is None:
        return
    if _under_file(path) or (
        path.exists() and (not path.is_dir() or any(path.iterdir()))
    ):
        raise ValueError(f"--save-raw는 새 폴더이거나 빈 폴더여야 함: {path}")


def check_out_path(out: Path | None, raw_dir: Path | None) -> None:
    """결과 파일을 끝에 저장할 수 있는 경로여야 통과. check_raw_dir과 같은 이유로 호출 전에 부른다."""
    if out is None:
        return
    if _under_file(out):
        raise ValueError(f"--out의 상위 경로가 폴더가 아님: {out}")
    if raw_dir and raw_dir.resolve().is_relative_to(out.resolve()):
        raise ValueError(f"--out이 --save-raw와 같거나 그 상위 경로임: {out}")


def fee_table_for(
    rows: Sequence[Mapping],
    work: Path,
    raw_rel: str,
    raw_sha: str,
    report_name: str | None,
) -> fee_input.FeeTable | None:
    """제2부 13절 표 정리본. 13절이 없거나 표를 못 읽으면 None."""
    sec = next(
        (
            r
            for r in rows
            if (r["part_seq"], r["source_section_no"]) == FEE_SECTION
            and r["char_start"] is not None
        ),
        None,
    )
    if sec is None:
        return None
    doc = {
        "rcept_no": "LOCAL",
        "sha256": raw_sha,
        "storage_path": raw_rel,
        "char_start": sec["char_start"],
        "char_end": sec["char_end"],
        "report_name": report_name or "",
    }
    result = fee_table.build_result(doc, work)
    if result["status"] != "OK":
        return None
    body = json.dumps(result, ensure_ascii=False, indent=1).encode("utf-8")
    write_new(fee_table.output_path(work, raw_sha), body)
    return fee_input.read(work, raw_sha)


def field_inputs(
    rows: Sequence[Mapping],
    *,
    etf: bool,
    fee: fee_input.FeeTable | None,
    raw_sha: str,
    parser: str,
) -> list[FieldInput]:
    """절 행 → 필드 입력. ETF면 환매 조건(redemption_terms)을 뺀다(일괄 처리와 같음)."""
    full = [
        r | {"raw_object_id": None, "raw_sha256": raw_sha, "parser_version": parser}
        for r in rows
    ]
    fields = [f for f in FIELDS if not (etf and f == "redemption_terms")]
    return [assemble_field_input(0, f, full, fee) for f in fields]


def call_field(ctx: Context, fi: FieldInput, raw_dir: Path | None = None) -> list[dict]:
    """필드 1건의 시도 envelope 목록. 상한에 걸려 한 번도 못 불렀으면 빈 목록.

    raw_dir를 주면 시도마다 응답 원문을 raw_dir/<필드>/attempt-<n>.json에 새 파일로 저장한다(진단용).
    """
    if not fi.sections:
        return [convert(fi, NO_INPUT)]
    prompt = ctx.prompts[fi.field_name]
    attempts: list[dict] = []
    for n in range(1, MAX_ATTEMPTS + 1):
        estimate = ctx.reserve(prompt.text, fi.input_text)
        if estimate is None:
            break
        result = ctx.client.converse(prompt.text, fi.input_text)
        est_in = int((len(prompt.text) + len(fi.input_text)) * EST_TOKENS_PER_CHAR)
        ctx.charge(
            estimate,
            est_in if result.input_tokens is None else result.input_tokens,
            ctx.client.params["maxTokens"]
            if result.output_tokens is None
            else result.output_tokens,
        )
        if raw_dir is not None and result.raw is not None:
            write_new(raw_dir / fi.field_name / f"attempt-{n}.json", result.raw)
        envelope = convert(fi, result.text, call_error=result.error)
        attempts.append(envelope)
        if result_status(envelope) != "FAILED":
            break
    return attempts


def run_llm(
    ctx: Context, fis: Sequence[FieldInput], raw_dir: Path | None = None
) -> tuple[dict[str, LlmRow], dict]:
    """(필드별 선택 행, 필드별 요약). 선택 행의 extraction_id는 이 문서 안에서만 쓰는 1부터의 번호.

    요약의 tries는 시도 순서대로 (status, reason_code). 호출 오류(CALL_FAILED)와 인용문 위치 실패
    (EVIDENCE_NOT_LOCATED)를 구분해 볼 수 있게 남긴다.
    """
    chosen: dict[str, dict] = {}
    summary: dict[str, dict] = {}
    for fi in fis:
        attempts = call_field(ctx, fi, raw_dir)
        summary[fi.field_name] = {
            "attempts": len(attempts),
            "tries": [
                {"status": a["status"], "reason_code": a.get("reason_code")}
                for a in attempts
            ],
            "status": None,
            "reason_code": None,
        }
        if attempts:
            ok = [a for a in attempts if result_status(a) != "FAILED"]
            chosen[fi.field_name] = (ok or attempts)[-1]
    key_risk = next((fi for fi in fis if fi.field_name == "key_risk_phrases"), None)
    rows = {}
    for n, (name, env) in enumerate(dedupe_document(chosen, key_risk).items(), 1):
        rows[name] = LlmRow(n, result_status(env), env)
        summary[name] |= {
            "status": env["status"],
            "reason_code": env.get("reason_code"),
        }
    return rows, summary


def make_context(
    work: Path, budget_usd: float, client: BedrockClient | None = None
) -> Context:
    """DB 없는 Context(conn=None). reserve·charge는 conn을 쓰지 않는다."""
    return Context(
        conn=None,
        data_root=work,
        run_id="local",
        client=client or BedrockClient(MODEL, max_retries=0),
        prompts=install_prompts(work),
        budget_usd=check_budget(budget_usd),
    )


def report(ctx: Context, summary: dict) -> dict:
    return {
        "enabled": True,
        "model": ctx.client.model,
        "region": REGION,
        "route": ROUTE,
        "budget_usd": ctx.budget_usd,
        "cost_usd": round(ctx.cost, 6),
        "calls": ctx.stats["calls"],
        "input_tokens": ctx.stats["input_tokens"],
        "output_tokens": ctx.stats["output_tokens"],
        "stop_reason": ctx.stop_reason,
        "max_attempts": MAX_ATTEMPTS,
        "prompts_sha256": {k: p.sha256 for k, p in ctx.prompts.items()},
        "fields": summary,
    }
