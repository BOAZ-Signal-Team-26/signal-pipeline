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
    for n, (rcept, row, sections) in enumerate(rows, 1):
        w.writerow(_row(n, rcept, row, sections))
    slots = len(docs) * len(ITEMS)
    return {
        "docs": len(docs),
        "slots": slots,
        "equal": slots - len(mismatches),
        "not_extracted_docs": not_extracted,
        "csv_equal": _sha(out.getvalue().encode("utf-8-sig"))
        == header["official_csv_sha256"],
        "mismatches": mismatches[:20],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("build", "check"))
    ap.add_argument("data_root", type=Path, help="signal-data 루트")
    ap.add_argument("--run-id", default=SCORE_RUN)
    args = ap.parse_args()
    path = snapshot_path(args.data_root, args.run_id)
    try:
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
    except (ValueError, FileExistsError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["equal"] == result["slots"] and result["csv_equal"] else 1


if __name__ == "__main__":
    sys.exit(main())
