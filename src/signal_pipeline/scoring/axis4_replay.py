"""축 4 고정 입력 재현(연구용, 이슈 #140 완료 조건 2). 공식 실행이 판정에 쓴 입력을 고정하고 다시 판정해 대조한다.

- build: DB를 읽기 전용 트랜잭션 하나(REPEATABLE READ, READ ONLY)로 읽어 스냅숏(jsonl.gz)을 새 파일로 쓴다.
  실행 기록(pipeline_run)·로컬 selection.json·input_manifest와 해시가 다르면 중단한다
- check: 스냅숏의 DocInput으로 judge_document를 다시 돌려 504문서 × 10항목 = 5,040칸의 판정 내용(score_payload)과
  사유(reason_code)를 대조하고, 같은 방식으로 만든 CSV가 공식 판정 CSV와 바이트 단위로 같은지 본다.
  키워드 자산은 실행 기록의 sha256과 같을 때만 쓴다. 전부 같을 때만 종료 코드 0
- DB 쓰기 없음. 스냅숏은 signal-data 아래 새 파일로만 쓰고(덮어쓰지 않음) S3 업로드는 하지 않는다

사용:
  DATABASE_URL=postgresql://... uv run python -m signal_pipeline.scoring.axis4_replay build ../signal-data
  uv run python -m signal_pipeline.scoring.axis4_replay check ../signal-data
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from signal_pipeline.common.storage import write_new
from signal_pipeline.scoring import axis4_store as store
from signal_pipeline.scoring.axis4_export import COLUMNS, SCORE_SQL, SECTION_SQL, _row
from signal_pipeline.scoring.axis4_inputs import build_doc_inputs
from signal_pipeline.scoring.axis4_rules import (
    ITEMS,
    DocInput,
    LlmRow,
    SectionRow,
    judge_document,
    validate_keywords,
)
from signal_pipeline.scoring.residual import KST

SNAPSHOT_VERSION = "axis4-replay-v1"
SCORE_RUN = "score-20261210T130234Z-ff1b"
DOC_KEYS = ("document_id", "rcept_no", "source_doc_key")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def snapshot_path(data_root: Path, run_id: str) -> Path:
    return data_root / "exports" / "axis4_cli" / f"replay__{run_id}.jsonl.gz"


def _local_run(data_root: Path, run_id: str) -> tuple[dict, dict, bytes]:
    run = json.loads(
        (data_root / "runs" / run_id / "run.json").read_text(encoding="utf-8")
    )
    selection_raw = (data_root / run["selection_manifest_path"]).read_bytes()
    manifest_raw = (data_root / run["input_manifest_path"]).read_bytes()
    if _sha(selection_raw) != run["selection_manifest_sha256"]:
        raise ValueError("selection.json 해시가 실행 기록과 다름")
    if _sha(manifest_raw) != run["input_manifest_sha256"]:
        raise ValueError("input_manifest.jsonl 해시가 실행 기록과 다름")
    return run, json.loads(selection_raw), manifest_raw


def _refs(payload: dict) -> list[int]:
    return [e["section_id"] for e in payload["evidence"]] + payload[
        "checked_section_ids"
    ]


def _doc_json(d: DocInput) -> dict:
    return {
        "sections": [list(vars(s).values()) for s in d.sections],
        "llm": {
            f: [r.extraction_id, r.result_status, r.value_json]
            for f, r in d.llm.items()
        },
        "etf_confirmed": d.etf_confirmed,
        "etf_by_name": d.etf_by_name,
    }


def doc_input(document_id: int, d: dict) -> DocInput:
    return DocInput(
        document_id=document_id,
        sections=tuple(SectionRow(*s) for s in d["sections"]),
        llm={f: LlmRow(*r) for f, r in d["llm"].items()},
        etf_confirmed=d["etf_confirmed"],
        etf_by_name=d["etf_by_name"],
    )


def build_snapshot(conn, data_root: Path, run_id: str) -> list[dict]:
    """헤더 1줄 + 문서 줄. conn은 읽기 전용 트랜잭션 안이어야 한다."""
    run, selection, manifest_raw = _local_run(data_root, run_id)
    config = json.loads(run["config_manifest"])
    db = conn.execute(
        "SELECT status, config_sha256, input_manifest_sha256, selection_manifest_sha256"
        " FROM raw.pipeline_run WHERE run_id = %s",
        (run_id,),
    ).fetchone()
    want = (
        "SUCCEEDED",
        run["config_sha256"],
        run["input_manifest_sha256"],
        run["selection_manifest_sha256"],
    )
    if db != want:
        raise ValueError(f"DB 실행 기록이 로컬 run.json과 다름: {db} != {want}")
    ids = [d["document_id"] for d in selection["documents"]]
    docs, inputs = build_doc_inputs(
        conn, config["llm_run_id"], config["parser_version"], ids
    )
    if [{k: d[k] for k in DOC_KEYS} for d in docs] != selection["documents"]:
        raise ValueError("DB 문서 목록이 selection.json과 다름")
    with conn.cursor(row_factory=dict_row) as cur:
        scores = cur.execute(
            SCORE_SQL, (run_id, store.run_metric_keys(conn, run_id))
        ).fetchall()
        sec_ids = {i for r in scores for i in _refs(r["score_payload"])}
        sections = {
            s["section_id"]: s for s in cur.execute(SECTION_SQL, (list(sec_ids),))
        }
    if len(scores) != len(ids) * len(ITEMS):
        raise ValueError(f"채점 행 수가 {len(ids) * len(ITEMS)}이 아님: {len(scores)}")
    expected: dict[int, dict[str, dict]] = {}
    for r in scores:
        p = r["score_payload"]
        expected.setdefault(r["document_id"], {})[p["item"]] = {
            "payload": p,
            "reason_code": r["reason_code"],
        }
    header = {
        "snapshot_version": SNAPSHOT_VERSION,
        "score_run_id": run_id,
        "llm_run_id": config["llm_run_id"],
        "parser_version": config["parser_version"],
        "keyword_asset": config["keyword_asset"],
        "rule_version": config["rule_version"],
        "selection_sha256": run["selection_manifest_sha256"],
        "input_manifest_sha256": _sha(manifest_raw),
        "official_csv_sha256": _sha((data_root / run["summary"]["csv"]).read_bytes()),
        "built_at": datetime.now(KST).isoformat(timespec="seconds"),
        "counts": {"docs": len(ids), "slots": len(scores)},
    }
    lines = [header]
    for d, di in zip(docs, inputs):
        exp = expected[d["document_id"]]
        refs = {i for e in exp.values() for i in _refs(e["payload"])}
        lines.append(
            {k: d[k] for k in DOC_KEYS}
            | {"input": _doc_json(di), "expected": [exp[i] for i in ITEMS]}
            | {"export_sections": [sections[i] for i in sorted(refs) if i in sections]}
        )
    return lines


def write_snapshot(lines: list[dict], path: Path) -> None:
    body = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
    write_new(path, gzip.compress(body.encode("utf-8"), mtime=0))


def read_snapshot(path: Path) -> tuple[dict, list[dict]]:
    text = gzip.decompress(path.read_bytes()).decode("utf-8")
    lines = [json.loads(x) for x in text.splitlines()]
    if lines[0].get("snapshot_version") != SNAPSHOT_VERSION:
        raise ValueError(f"스냅숏 버전이 다름: {lines[0].get('snapshot_version')!r}")
    return lines[0], lines[1:]


def keywords_for(header: dict) -> dict:
    """패키지 키워드 자산. 실행 기록의 sha256과 다르면 ValueError."""
    raw = store.read_asset()
    if _sha(raw) != header["keyword_asset"]["sha256"]:
        raise ValueError("키워드 자산이 공식 실행 때와 다름")
    return validate_keywords(json.loads(raw.decode("utf-8")))


def _norm(x: object) -> object:
    return json.loads(json.dumps(x, ensure_ascii=False))


def replay(header: dict, docs: list[dict]) -> dict:
    """5,040칸 대조와 CSV 바이트 대조. 반환: 요약 dict(mismatches는 앞 20건)."""
    keywords = keywords_for(header)
    mismatches, rows, not_extracted = [], [], 0
    for d in docs:
        if [e["payload"]["item"] for e in d["expected"]] != list(ITEMS):
            raise ValueError(f"스냅숏의 공식 판정이 10항목이 아님: {d['rcept_no']}")
        judgments = judge_document(doc_input(d["document_id"], d["input"]), keywords)
        not_extracted += judgments[0].reason_code == "DOCUMENT_NOT_EXTRACTED"
        sections = {s["section_id"]: s for s in d["export_sections"]}
        for j, exp in zip(judgments, d["expected"]):
            got = {"payload": _norm(store.payload(j)), "reason_code": j.reason_code}
            if got != exp:
                mismatches.append(
                    {
                        "rcept_no": d["rcept_no"],
                        "item": j.item,
                        "got": got,
                        "expected": exp,
                    }
                )
            rows.append(
                (
                    d["rcept_no"],
                    {"score_payload": got["payload"], "reason_code": j.reason_code},
                    sections,
                )
            )
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    csv_error = None
    for n, (rcept, row, sections) in enumerate(rows, 1):
        try:
            w.writerow(_row(n, rcept, row, sections))
        except KeyError as error:  # 공식 판정에 없던 근거 절. 판정 불일치에도 잡힌다
            csv_error = (
                f"{rcept} {row['score_payload']['item']}: 스냅숏에 없는 절 {error}"
            )
            break
    slots = len(docs) * len(ITEMS)
    return {
        "docs": len(docs),
        "slots": slots,
        "equal": slots - len(mismatches),
        "not_extracted_docs": not_extracted,
        "csv_equal": csv_error is None
        and _sha(out.getvalue().encode("utf-8-sig")) == header["official_csv_sha256"],
        "csv_error": csv_error,
        "mismatches": mismatches[:20],
    }


LLM_ITEMS = ("나2", "4.1", "4.2")


def fresh_sample(docs: list[dict], data_root: Path, n: int) -> list[dict]:
    """추출된 문서 중 PDF가 있는 것을 sha256(접수번호) 순으로 n건. 고른 방식이 매번 같다."""
    ok = [
        d
        for d in docs
        if d["input"]["sections"]
        and (data_root / "raw/dart" / d["rcept_no"] / "body_pdf__v1.pdf").exists()
    ]
    return sorted(ok, key=lambda d: _sha(d["rcept_no"].encode()))[:n]


def agreement(pairs: list[tuple[str, str, str]]) -> dict:
    """[(항목, 새 판정값, 공식 판정값)] → 항목별 일치 수와 「공식→새」 상태 교차표."""
    out: dict[str, dict] = {}
    for item, got, exp in pairs:
        row = out.setdefault(item, {"n": 0, "equal": 0, "cross": {}})
        row["n"] += 1
        row["equal"] += got == exp
        key = f"{exp}→{got}"
        row["cross"][key] = row["cross"].get(key, 0) + 1
    return out


def fresh(
    header: dict,
    docs: list[dict],
    data_root: Path,
    *,
    sample: int,
    budget_usd: float,
    save_raw: Path | None = None,
) -> dict:
    """새 PDF 경로 + LLM 새 호출로 sample건을 판정해 공식 판정과 대조한다. 비용 상한 하나를 모든 문서가 함께 쓴다.

    ETF는 공식 입력의 보고서명 규칙 값을 그대로 넘겨, 차이가 LLM·PDF 경로에서만 나오게 한다.
    상한에 걸리면 그 문서부터 빼고, 끝낸 문서 수와 실제 분모를 보고한다.
    """
    import tempfile
    from argparse import Namespace

    from signal_pipeline.scoring import axis4_llm, axis4_new

    if sample < 1:
        raise ValueError(f"--sample은 1 이상이어야 함: {sample}")
    axis4_llm.check_raw_dir(save_raw)
    keywords_for(header)
    picked = fresh_sample(docs, data_root, sample)
    pairs, done, diffs, stopped_at = [], [], [], None
    with tempfile.TemporaryDirectory(prefix="axis4-fresh-") as tmp:
        ctx = axis4_llm.make_context(Path(tmp), budget_usd)
        for d in picked:
            args = Namespace(
                etf="yes" if d["input"]["etf_by_name"] else "no",
                report_name=None,
                risk_grade=None,
                corp_code=None,
                with_llm=True,
                budget_usd=budget_usd,
                save_raw=save_raw / d["rcept_no"] if save_raw else None,
            )
            pdf = data_root / "raw/dart" / d["rcept_no"] / "body_pdf__v1.pdf"
            out = axis4_new.score_pdf(pdf, args, ctx=ctx)
            if out["llm"].get("stop_reason"):
                stopped_at = d["rcept_no"]
                break
            got = {
                j["item"]: j["status"]
                for g in out["part_a"]["sections"]
                for j in g["judgments"]
            }
            exp = {e["payload"]["item"]: e["payload"]["status"] for e in d["expected"]}
            pairs += [(i, got[i], exp[i]) for i in ITEMS]
            diffs += [
                {
                    "rcept_no": d["rcept_no"],
                    "item": j["item"],
                    "got": j["status"],
                    "expected": exp[j["item"]],
                    "reason_code": j.get("reason_code"),
                    "extraction": out["extraction"],
                    "llm_fields": out["llm"]["fields"],
                }
                for g in out["part_a"]["sections"]
                for j in g["judgments"]
                if j["status"] != exp[j["item"]]
            ]
            done.append(d["rcept_no"])
        llm = axis4_llm.report(ctx, {})
    llm_items = [p for p in pairs if p[0] in LLM_ITEMS]
    kw_items = [p for p in pairs if p[0] not in LLM_ITEMS]
    return {
        "sample": sample,
        "completed_docs": len(done),
        "stopped_at": stopped_at,
        "llm_items": {
            "n": len(llm_items),
            "equal": sum(g == e for _, g, e in llm_items),
        },
        "keyword_items": {
            "n": len(kw_items),
            "equal": sum(g == e for _, g, e in kw_items),
        },
        "by_item": agreement(pairs),
        **{
            k: llm[k]
            for k in (
                "cost_usd",
                "calls",
                "input_tokens",
                "output_tokens",
                "stop_reason",
                "model",
                "route",
            )
        },
        "mismatches": diffs,
        "docs": done,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("build", "check", "fresh"))
    ap.add_argument("data_root", type=Path, help="signal-data 루트")
    ap.add_argument("--run-id", default=SCORE_RUN)
    ap.add_argument("--sample", type=int, default=50, help="fresh: 문서 수")
    ap.add_argument("--budget-usd", type=float, help="fresh: 전체 비용 상한(USD)")
    ap.add_argument(
        "--save-raw",
        type=Path,
        help="fresh: 응답 원문 저장 폴더(signal-data 밖, 새 폴더나 빈 폴더)",
    )
    args = ap.parse_args()
    path = snapshot_path(args.data_root, args.run_id)
    try:
        if args.cmd == "fresh":
            if args.save_raw and args.save_raw.resolve().is_relative_to(
                args.data_root.resolve()
            ):
                raise ValueError("--save-raw는 signal-data 밖이어야 함")
            result = fresh(
                *read_snapshot(path),
                args.data_root,
                sample=args.sample,
                budget_usd=args.budget_usd,
                save_raw=args.save_raw,
            )
            print(json.dumps(result, ensure_ascii=False, indent=1))
            return 0 if result["completed_docs"] == args.sample else 1
        if args.cmd == "build":
            url = os.environ.get("DATABASE_URL")
            if not url:
                print("DATABASE_URL 환경 변수가 필요하다", file=sys.stderr)
                return 2
            with psycopg.connect(
                url, options="-c search_path=raw,staging,mart"
            ) as conn:
                conn.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
                lines = build_snapshot(conn, args.data_root, args.run_id)
                conn.rollback()
            write_snapshot(lines, path)
            print(f"{path}: 문서 {len(lines) - 1}건")
            return 0
        result = replay(*read_snapshot(path))
    except (ValueError, RuntimeError, FileExistsError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["equal"] == result["slots"] and result["csv_equal"] else 1


if __name__ == "__main__":
    sys.exit(main())
