"""로컬 내보내기 CSV·JSON을 대시보드 계약(official.json + Parquet)으로 변환하는 CLI.

실행 예:
    uv run --with-requirements dashboard/requirements.txt \
        python dashboard/build_exports.py \
        --residual-csv ../signal-data/exports/residual/axis4_residual__20261128.csv \
        --residual-json ../signal-data/exports/residual/axis4_residual__20261128.json \
        --judgments-csv ../signal-data/exports/runs/score-20261124T155900Z-7260/axis4_judgments.csv \
        --sanction-csv ../signal-data/exports/axis4_sanction/negative_control__20261125.csv \
        --out-root ../signal-data/exports/dashboard
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from constants import (
    AXIS4_ITEM_MAP,
    AXIS4_ITEM_ORDER,
    CONTRACT_VERSION,
    assert_public_columns,
)

KST = timezone(timedelta(hours=9))
EXPECTED_AXIS4_ITEMS = frozenset(AXIS4_ITEM_ORDER)


def sha256_file(path: Path) -> str:
    """파일의 SHA-256 16진수 해시를 계산한다."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    return int(value.strip())


def _parse_float(value: str | None) -> float | None:
    if value is None or value.strip() == "":
        return None
    return float(value.strip())


def _clean_str(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text if text != "" else None


def load_residual_rows(residual_csv: Path) -> list[dict[str, Any]]:
    """잔차 회귀 CSV를 대시보드 문서 계약 행 목록으로 변환하고 (corp_code, fund_key) 유일성을 검사한다."""
    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    with residual_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            corp_code = raw["운용사코드"].strip()
            fund_key = raw["묶음키"].strip()
            composite = (corp_code, fund_key)
            if composite in seen_keys:
                raise ValueError(
                    f"잔차 CSV에 중복 펀드 묶음이 있음: {corp_code} / {fund_key}"
                )
            seen_keys.add(composite)
            rows.append(
                {
                    "corp_code": corp_code,
                    "manager": raw["운용사"].strip(),
                    "fund_key": fund_key,
                    "rcept_no": _clean_str(raw.get("대표접수번호")),
                    "risk_grade": _parse_int(raw.get("위험등급")),
                    "is_etf": raw["ETF"].strip() == "1",
                    "manager_group_count": int(raw["운용사_묶음수"].strip()),
                    "axis4_met_count": _parse_int(raw.get("있음")),
                    "axis4_unmet_count": _parse_int(raw.get("없음")),
                    "axis4_undetermined_count": _parse_int(raw.get("판정불가")),
                    "axis4_na_count": _parse_int(raw.get("적용대상아님")),
                    "axis4_unmet_ratio": _parse_float(raw.get("없음비율")),
                    "axis4_fitted_a": _parse_float(raw.get("적합값_A")),
                    "axis4_residual_a": _parse_float(raw.get("잔차_A")),
                    "axis4_fitted_b": _parse_float(raw.get("적합값_B")),
                    "axis4_residual_b": _parse_float(raw.get("잔차_B")),
                    "exclude_reason": _clean_str(raw.get("제외사유")),
                    # 파트 B(축 1·2) 합류 전 슬롯: 파트 A와 절대 합산하지 않음
                    "part_b_status": "PENDING",
                    "axis1_raw": None,
                    "axis2_raw": None,
                    "part_b_score": None,
                    "part_b_percentile": None,
                    "part_b_grade_5": None,
                    "part_b_residual_b": None,
                }
            )
    if not rows:
        raise ValueError(f"잔차 CSV가 비어 있음: {residual_csv}")
    assert_public_columns(rows[0].keys(), "dashboard_documents")
    return rows


PART_B_FIELDS = (
    "axis1_raw",
    "axis2_raw",
    "part_b_score",
    "part_b_percentile",
    "part_b_residual_b",
)


def apply_part_b(
    doc_rows: list[dict[str, Any]], part_b_csv: Path
) -> list[dict[str, Any]]:
    """`signal_pipeline.scoring.part_b` 출력 CSV로 파트 B 칼럼을 채운 새 행 목록을 돌려준다.

    펀드 묶음(corp_code, fund_key)마다 한 행이 있어야 하고, 대표 접수번호가 같아야 한다.
    """
    with part_b_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        part_b = {(r["corp_code"], r["fund_key"]): r for r in csv.DictReader(fh)}
    out: list[dict[str, Any]] = []
    for row in doc_rows:
        pb = part_b.get((row["corp_code"], row["fund_key"]))
        if pb is None or pb["rcept_no"] != row["rcept_no"]:
            raise ValueError(
                f"파트 B CSV에 펀드 묶음이 없거나 대표 문서가 다름: {row['corp_code']} / {row['fund_key']}"
            )
        out.append(
            row
            | {
                "part_b_status": pb["part_b_status"],
                "part_b_grade_5": _parse_int(pb["part_b_grade_5"]),
            }
            | {k: _parse_float(pb[k]) for k in PART_B_FIELDS}
        )
    if len(part_b) != len(out):
        raise ValueError(
            f"파트 B CSV 행 수({len(part_b)})가 펀드 묶음 수({len(out)})와 다름"
        )
    return out


def load_judgment_rows(
    judgments_csv: Path,
    allowed_rcepts: set[str],
) -> list[dict[str, Any]]:
    """축 4 판정 CSV에서 대표 문서 집합의 10항목 행만 추출·보강한다."""
    rows: list[dict[str, Any]] = []
    with judgments_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            rcept_no = raw["접수번호"].strip()
            if rcept_no not in allowed_rcepts:
                continue
            item_code = raw["항목"].strip()
            meta = AXIS4_ITEM_MAP.get(item_code)
            if meta is None:
                raise ValueError(f"알 수 없는 축 4 항목 코드: {item_code}")
            rows.append(
                {
                    "rcept_no": rcept_no,
                    "item": item_code,
                    "item_name": meta["item_name"],
                    "legal_basis": meta["legal_basis"],
                    "status": raw["판정값"].strip(),
                    "evidence_sections": _clean_str(raw.get("근거절")),
                    "quote_or_reason": _clean_str(raw.get("인용문장_또는_사유")),
                }
            )
    if not rows:
        raise ValueError(f"대표 문서에 해당하는 축 4 판정 행이 없음: {judgments_csv}")
    assert_public_columns(rows[0].keys(), "axis4_judgments")
    return rows


def verify_residual_matches_judgments(
    doc_rows: list[dict[str, Any]],
    judgment_rows: list[dict[str, Any]],
    *,
    require_all_10: bool = True,
) -> None:
    """문서당 고유 10항목 완전성과 잔차–판정 상태 건수 불일치 0건을 검증한다."""
    counts_by_rcept: dict[str, Counter[str]] = {}
    items_by_rcept: dict[str, set[str]] = {}
    duplicate_items: list[str] = []

    for row in judgment_rows:
        rcept = row["rcept_no"]
        item = row["item"]
        seen = items_by_rcept.setdefault(rcept, set())
        if item in seen:
            duplicate_items.append(f"{rcept}:{item}")
        seen.add(item)
        counts_by_rcept.setdefault(rcept, Counter())[row["status"]] += 1

    if duplicate_items:
        preview = ", ".join(duplicate_items[:5])
        raise ValueError(
            f"축 4 판정 CSV에 중복 (접수번호, 항목) {len(duplicate_items)}건: {preview}"
        )

    mismatches: list[str] = []
    for doc in doc_rows:
        rcept = doc["rcept_no"]
        if rcept is None:
            continue
        actual = counts_by_rcept.get(rcept)
        if actual is None:
            mismatches.append(f"{rcept}: 판정 행 누락")
            continue
        if require_all_10:
            doc_items = items_by_rcept.get(rcept, set())
            if doc_items != EXPECTED_AXIS4_ITEMS:
                missing = sorted(EXPECTED_AXIS4_ITEMS - doc_items)
                extra = sorted(doc_items - EXPECTED_AXIS4_ITEMS)
                mismatches.append(f"{rcept}: 항목 불일치(누락={missing}, 추가={extra})")
                continue
        expected = {
            "있음": doc["axis4_met_count"] or 0,
            "없음": doc["axis4_unmet_count"] or 0,
            "판정 불가": doc["axis4_undetermined_count"] or 0,
            "적용 대상 아님": doc["axis4_na_count"] or 0,
        }
        for status, exp_cnt in expected.items():
            act_cnt = actual.get(status, 0)
            if act_cnt != exp_cnt:
                mismatches.append(f"{rcept}({status}): 잔차={exp_cnt}, 판정={act_cnt}")
    if mismatches:
        preview = "; ".join(mismatches[:5])
        raise ValueError(
            f"잔차 CSV와 축 4 판정 CSV의 항목 건수 불일치 {len(mismatches)}건: {preview}"
        )


def load_sanction_rows(sanction_csv: Path) -> list[dict[str, Any]]:
    """법인 단위 축 4 제재 대조군 비교 CSV를 계약 행 목록으로 변환한다."""
    rows: list[dict[str, Any]] = []
    with sanction_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for raw in reader:
            rows.append(
                {
                    "manager": raw["운용사"].strip(),
                    "group": raw["집단"].strip(),
                    "document_count": int(raw["문서수"].strip()),
                    "unmet_ratio_3_2": _parse_float(raw.get("없음비율_3.2")),
                    "unmet_ratio_3_3": _parse_float(raw.get("없음비율_3.3")),
                    "unmet_ratio_3_4": _parse_float(raw.get("없음비율_3.4")),
                    "unmet_ratio_4_1": _parse_float(raw.get("없음비율_4.1")),
                    "unmet_ratio_4_2": _parse_float(raw.get("없음비율_4.2")),
                    "unmet_ratio_discriminating_5": _parse_float(
                        raw.get("없음비율_판별 5항목")
                    ),
                    "unmet_ratio_all_10": _parse_float(raw.get("없음비율_전체 10항목")),
                }
            )
    if not rows:
        raise ValueError(f"제재 대조군 CSV가 비어 있음: {sanction_csv}")
    assert_public_columns(rows[0].keys(), "sanction_validation")
    return rows


def sanitize_residual_summary(raw_summary: dict[str, Any]) -> dict[str, Any]:
    """공개 금지 로컬 파일 경로를 제거하고 파일명·해시만 남긴다."""
    cleaned = json.loads(json.dumps(raw_summary))
    inputs = cleaned.get("inputs")
    if isinstance(inputs, dict):
        for meta in inputs.values():
            if isinstance(meta, dict) and "path" in meta:
                meta["file_name"] = Path(str(meta.pop("path"))).name
    return cleaned


def infer_baseline_date(doc_rows: list[dict[str, Any]]) -> str:
    """대표 접수번호(YYYYMMDDxxxxxx) 중 가장 늦은 접수일을 YYYY-MM-DD로 반환한다."""
    dates = [
        row["rcept_no"][:8]
        for row in doc_rows
        if row["rcept_no"]
        and len(row["rcept_no"]) >= 8
        and row["rcept_no"][:8].isdigit()
    ]
    if not dates:
        return datetime.now(KST).strftime("%Y-%m-%d")
    latest = max(dates)
    return f"{latest[:4]}-{latest[4:6]}-{latest[6:8]}"


def build_sanction_summary(
    sanction_rows: list[dict[str, Any]], audit: dict[str, Any] | None = None
) -> dict[str, Any]:
    """법인 단위 비교 요약과 대조군 감사 정밀도를 만든다. audit이 없으면 정밀도는 PENDING."""
    sanctioned = [r for r in sanction_rows if r["group"] == "제재 있음"]
    control = [r for r in sanction_rows if r["group"] == "대조군 후보"]

    def _mean(rows: list[dict[str, Any]], key: str) -> float | None:
        vals = [r[key] for r in rows if r[key] is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    summary = {
        "firm_level_note": (
            "문서를 제출한 운용사 16곳의 금감원 제재 21건 중 투자설명서 기재 관련 제재는 0건으로 "
            "확인되어 법인 단위 비교는 음성 결과로 보고함(11월 24일 PM 결정, 2인 독립 판정 검증 중)."
        ),
        "sanctioned_managers": len(sanctioned),
        "control_managers": len(control),
        "sanctioned_mean_unmet_all_10": _mean(sanctioned, "unmet_ratio_all_10"),
        "control_mean_unmet_all_10": _mean(control, "unmet_ratio_all_10"),
        "sanctioned_mean_unmet_5": _mean(sanctioned, "unmet_ratio_discriminating_5"),
        "control_mean_unmet_5": _mean(control, "unmet_ratio_discriminating_5"),
        "audit_precision_status": "PENDING",
        "audit_precision_note": (
            "대조군 감사 표본 2인 독립 판정(분석·리서치(민석)·데이터 사이언스(다빈)) 완료 후 "
            "전체·항목별 정밀도와 Wilson 95% 신뢰구간을 반영 예정(12월 2일 마감)."
        ),
        "audit_overall": None,
        "audit_by_item": [],
    }
    if audit is None:
        return summary
    return {
        **summary,
        "firm_level_note": audit.get("firm_level_note", summary["firm_level_note"]),
        "audit_precision_status": audit["status"],
        "audit_precision_note": audit["judge"],
        "audit_overall": audit["overall"],
        "audit_by_item": audit["by_item"],
    }


def load_audit_precision(audit_json: Path) -> dict[str, Any]:
    """감사 표본 정밀도 JSON(signal-data exports/axis4_sanction/audit_precision__*.json)을 읽는다."""
    audit = json.loads(audit_json.read_text(encoding="utf-8"))
    missing = [k for k in ("status", "judge", "overall", "by_item") if k not in audit]
    if missing:
        raise ValueError(f"감사 정밀도 JSON에 없는 키: {missing} ({audit_json})")
    return audit


REWRITE_COLUMNS = (
    "rcept_no",
    "part_no",
    "section_no",
    "section_title",
    "original_excerpt",
    "simplified_text",
    "meaning_preserved",
)


def load_rewrite_rows(
    rewrite_jsonl: Path, allowed_rcepts: set[str]
) -> list[dict[str, Any]]:
    """쉬운 문장 변환 결과(scoring/rewrite.py 출력)에서 표시 허용 행만 읽는다.

    의미 보존 검사를 통과하지 못한 행(display_allowed 거짓)은 게시본에 넣지 않는다.
    대표 문서가 아닌 접수번호는 화면에서 찾을 수 없으므로 오류로 멈춘다.
    """
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(
        rewrite_jsonl.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        if raw.get("rcept_no") not in allowed_rcepts:
            raise ValueError(
                f"{rewrite_jsonl}:{line_no} 접수번호 {raw.get('rcept_no')}는 대표 문서가 아님"
            )
        if raw.get("display_allowed") is True and raw.get("simplified_text"):
            rows.append({col: raw.get(col) for col in REWRITE_COLUMNS})
    if rows:
        assert_public_columns(rows[0].keys(), "section_scores")
    return rows


def _write_parquet(rows: list[dict[str, Any]], dest: Path, schema: Any) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(table, dest, compression="snappy")


def _write_json_atomic(dest: Path, payload: dict[str, Any]) -> None:
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(dest)


def build_exports(
    *,
    residual_csv: Path,
    residual_json: Path,
    judgments_csv: Path,
    out_root: Path,
    score_run_id: str | None = None,
    sanction_csv: Path | None = None,
    part_b_csv: Path | None = None,
    allow_sha_mismatch: bool = False,
    require_all_10: bool = True,
    audit_json: Path | None = None,
    rewrite_jsonl: Path | None = None,
) -> Path:
    """대시보드 계약 파일 묶음(official.json + runs/{score_run_id}/)을 원자적으로 생성한다."""
    import pyarrow as pa

    # 1단계: 파일 쓰기 전에 모든 입력 파싱·해시·전수 대조 완료
    raw_summary = json.loads(residual_json.read_text(encoding="utf-8"))
    expected_sha = raw_summary.get("inputs", {}).get("judgments_csv", {}).get("sha256")
    actual_sha = sha256_file(judgments_csv)
    # 해시가 없거나 비어 있어도 같은 실행인지 확인할 수 없으므로 게시하지 않음(Codex 반대 관점 리뷰)
    if actual_sha != expected_sha and not allow_sha_mismatch:
        raise ValueError(
            "판정 CSV 해시가 잔차 요약 JSON의 입력 해시(inputs.judgments_csv.sha256)와 "
            "다르거나 요약 JSON에 없습니다. 같은 실행의 판정 CSV를 지정하거나 "
            "--allow-sha-mismatch를 사용하세요."
        )

    if audit_json is not None and sanction_csv is None:
        raise ValueError("--audit-precision-json은 --sanction-csv와 함께 줘야 한다")
    resolved_run_id = score_run_id or judgments_csv.parent.name
    doc_rows = load_residual_rows(residual_csv)
    allowed_rcepts = {r["rcept_no"] for r in doc_rows if r["rcept_no"] is not None}
    judgment_rows = load_judgment_rows(judgments_csv, allowed_rcepts)
    verify_residual_matches_judgments(
        doc_rows, judgment_rows, require_all_10=require_all_10
    )
    cleaned_summary = sanitize_residual_summary(raw_summary)
    if part_b_csv is not None:
        doc_rows = apply_part_b(doc_rows, part_b_csv)

    rewrite_rows = (
        load_rewrite_rows(rewrite_jsonl, allowed_rcepts)
        if rewrite_jsonl is not None
        else []
    )

    sanction_rows: list[dict[str, Any]] | None = None
    sanction_summary: dict[str, Any] | None = None
    if sanction_csv is not None:
        sanction_rows = load_sanction_rows(sanction_csv)
        audit = load_audit_precision(audit_json) if audit_json is not None else None
        sanction_summary = build_sanction_summary(sanction_rows, audit)

    doc_schema = pa.schema(
        [
            ("corp_code", pa.string()),
            ("manager", pa.string()),
            ("fund_key", pa.string()),
            ("rcept_no", pa.string()),
            ("risk_grade", pa.int8()),
            ("is_etf", pa.bool_()),
            ("manager_group_count", pa.int32()),
            ("axis4_met_count", pa.int16()),
            ("axis4_unmet_count", pa.int16()),
            ("axis4_undetermined_count", pa.int16()),
            ("axis4_na_count", pa.int16()),
            ("axis4_unmet_ratio", pa.float64()),
            ("axis4_fitted_a", pa.float64()),
            ("axis4_residual_a", pa.float64()),
            ("axis4_fitted_b", pa.float64()),
            ("axis4_residual_b", pa.float64()),
            ("exclude_reason", pa.string()),
            ("part_b_status", pa.string()),
            ("axis1_raw", pa.float64()),
            ("axis2_raw", pa.float64()),
            ("part_b_score", pa.float64()),
            ("part_b_percentile", pa.float64()),
            ("part_b_grade_5", pa.int8()),
            ("part_b_residual_b", pa.float64()),
        ]
    )
    judg_schema = pa.schema(
        [
            ("rcept_no", pa.string()),
            ("item", pa.string()),
            ("item_name", pa.string()),
            ("legal_basis", pa.string()),
            ("status", pa.string()),
            ("evidence_sections", pa.string()),
            ("quote_or_reason", pa.string()),
        ]
    )
    rewrite_schema = pa.schema(
        [
            ("rcept_no", pa.string()),
            ("part_no", pa.int16()),
            ("section_no", pa.int16()),
            ("section_title", pa.string()),
            ("original_excerpt", pa.string()),
            ("simplified_text", pa.string()),
            ("meaning_preserved", pa.bool_()),
        ]
    )
    sanction_schema = pa.schema(
        [
            ("manager", pa.string()),
            ("group", pa.string()),
            ("document_count", pa.int32()),
            ("unmet_ratio_3_2", pa.float64()),
            ("unmet_ratio_3_3", pa.float64()),
            ("unmet_ratio_3_4", pa.float64()),
            ("unmet_ratio_4_1", pa.float64()),
            ("unmet_ratio_4_2", pa.float64()),
            ("unmet_ratio_discriminating_5", pa.float64()),
            ("unmet_ratio_all_10", pa.float64()),
        ]
    )

    # 2단계: 새 스테이징 폴더에 전체 파일을 완성한 뒤 기존 게시 폴더를 덮어쓰지 않고 게시
    runs_root = out_root / "runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    suffix = uuid.uuid4().hex[:8]
    stage_dir = runs_root / f".staging-{resolved_run_id}-{suffix}"
    stage_dir.mkdir(parents=True, exist_ok=False)

    def _unique_name() -> str:
        ts = datetime.now(KST).strftime("%Y%m%dT%H%M%S")
        return f"{resolved_run_id}__pub-{ts}-{uuid.uuid4().hex[:8]}"

    publish_dir_name = resolved_run_id
    if (runs_root / publish_dir_name).exists():
        publish_dir_name = _unique_name()
    final_dir = runs_root / publish_dir_name

    promoted = False
    try:
        _write_parquet(doc_rows, stage_dir / "dashboard_documents.parquet", doc_schema)
        _write_parquet(
            judgment_rows, stage_dir / "axis4_judgments.parquet", judg_schema
        )
        _write_json_atomic(stage_dir / "residual_summary.json", cleaned_summary)

        # 게시 폴더 이름은 rename 뒤에 확정되므로 파일 이름만 두고 경로는 나중에 붙임
        files_map: dict[str, str | None] = {
            "documents": "dashboard_documents.parquet",
            "axis4_judgments": "axis4_judgments.parquet",
            "residual_summary": "residual_summary.json",
            "sanction_validation": None,
            "sanction_summary": None,
            "section_scores": None,
            "sensitivity_summary": None,
        }

        if sanction_rows is not None and sanction_summary is not None:
            _write_parquet(
                sanction_rows,
                stage_dir / "sanction_validation.parquet",
                sanction_schema,
            )
            _write_json_atomic(stage_dir / "sanction_summary.json", sanction_summary)
            files_map["sanction_validation"] = "sanction_validation.parquet"
            files_map["sanction_summary"] = "sanction_summary.json"

        if rewrite_rows:
            _write_parquet(
                rewrite_rows, stage_dir / "section_scores.parquet", rewrite_schema
            )
            files_map["section_scores"] = "section_scores.parquet"

        try:
            stage_dir.rename(final_dir)
        except OSError:
            # 같은 score_run_id를 동시에 처음 게시하면 다른 빌드가 먼저 폴더를 만들 수 있음.
            # 덮어쓰지 않고 새 이름으로 한 번 더 시도함(Codex 반대 관점 리뷰)
            if not final_dir.exists():
                raise
            publish_dir_name = _unique_name()
            final_dir = runs_root / publish_dir_name
            stage_dir.rename(final_dir)
        promoted = True
        files_map = {
            k: (None if v is None else f"runs/{publish_dir_name}/{v}")
            for k, v in files_map.items()
        }

        official = {
            "contract_version": CONTRACT_VERSION,
            "score_run_id": resolved_run_id,
            "baseline_date": infer_baseline_date(doc_rows),
            "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
            "residual_default_model": "model_b",
            "has_part_b": part_b_csv is not None,
            "has_rewrites": bool(rewrite_rows),
            "has_sanction_audit": bool(
                sanction_summary
                and sanction_summary["audit_precision_status"] != "PENDING"
            ),
            "files": files_map,
        }
        official_path = out_root / "official.json"
        _write_json_atomic(official_path, official)
    except Exception:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        if promoted and final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        raise

    return official_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="대시보드용 Parquet·JSON 내보내기 생성"
    )
    parser.add_argument("--residual-csv", type=Path, required=True)
    parser.add_argument("--residual-json", type=Path, required=True)
    parser.add_argument("--judgments-csv", type=Path, required=True)
    parser.add_argument("--sanction-csv", type=Path, default=None)
    parser.add_argument("--part-b-csv", type=Path, default=None)
    parser.add_argument("--audit-precision-json", type=Path, default=None)
    parser.add_argument("--rewrite-jsonl", type=Path, default=None)
    parser.add_argument("--score-run-id", type=str, default=None)
    parser.add_argument("--out-root", type=Path, required=True)
    parser.add_argument("--allow-sha-mismatch", action="store_true")
    args = parser.parse_args()

    official_path = build_exports(
        residual_csv=args.residual_csv,
        residual_json=args.residual_json,
        judgments_csv=args.judgments_csv,
        out_root=args.out_root,
        score_run_id=args.score_run_id,
        sanction_csv=args.sanction_csv,
        part_b_csv=args.part_b_csv,
        allow_sha_mismatch=args.allow_sha_mismatch,
        audit_json=args.audit_precision_json,
        rewrite_jsonl=args.rewrite_jsonl,
    )
    print(f"내보내기 생성 완료: {official_path}")


if __name__ == "__main__":
    main()
