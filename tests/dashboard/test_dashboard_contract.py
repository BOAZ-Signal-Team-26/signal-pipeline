"""대시보드 내보내기 계약·공개 식별자·전수 대조 로직 단위 테스트."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

DASHBOARD_DIR = Path(__file__).resolve().parents[2] / "dashboard"
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

from build_exports import (
    apply_part_b,
    build_exports,
    build_sanction_summary,
    infer_baseline_date,
    load_audit_precision,
    load_residual_rows,
    load_rewrite_rows,
    sanitize_residual_summary,
    sha256_file,
    verify_residual_matches_judgments,
)
from constants import (
    AXIS4_ITEM_ORDER,
    FORBIDDEN_EXPORT_COLUMNS,
    assert_public_columns,
    axis4_section_rows,
)


def _ten_item_judgments(
    rcept_no: str, *, unmet_items: set[str] | None = None
) -> list[dict[str, str]]:
    unmet = unmet_items or set()
    return [
        {
            "rcept_no": rcept_no,
            "item": item,
            "status": "없음" if item in unmet else "있음",
        }
        for item in AXIS4_ITEM_ORDER
    ]


def test_axis4_item_order_has_10_items() -> None:
    assert len(AXIS4_ITEM_ORDER) == 10
    assert set(AXIS4_ITEM_ORDER) == {
        "나1",
        "나2",
        "3.1",
        "3.2",
        "3.3",
        "3.4",
        "4.1",
        "4.2",
        "4.3",
        "11.2",
    }


def test_axis4_section_rows_groups_by_source_section() -> None:
    judgments = _ten_item_judgments("20260929000001", unmet_items={"3.3"})
    judgments[AXIS4_ITEM_ORDER.index("4.1")]["status"] = "판정 불가"
    rows = axis4_section_rows(judgments)

    by_section = {r["부·절"]: r for r in rows}
    assert sum(r["있음"] + r["없음"] + r["판정 불가"] for r in rows) == 10
    sec10 = by_section["제2부 10절"]
    assert sec10["항목"] == "3.1 · 3.2 · 3.3"
    assert (sec10["있음"], sec10["없음"]) == (2, 1)
    assert sec10["감점 사유"] == "3.3 위험등급 의미와 유의사항(없음)"
    assert "4.1 수수료와 보수(판정 불가)" in by_section["제2부 13절"]["감점 사유"]
    assert by_section["표지"]["감점 사유"] == "없음"
    assert rows[0]["부·절"] == "제2부 7·8·9절"  # 점검표 항목 순서를 따름


def test_assert_public_columns_rejects_forbidden() -> None:
    assert_public_columns(["fund_key", "rcept_no", "axis4_residual_b"], "docs")
    for col in FORBIDDEN_EXPORT_COLUMNS:
        with pytest.raises(ValueError, match="공개 금지 칼럼"):
            assert_public_columns(["fund_key", col], "docs")


def test_sanitize_residual_summary_removes_local_paths() -> None:
    raw = {
        "groups": 2,
        "inputs": {
            "judgments_csv": {
                "path": "../signal-data/exports/runs/score-1/axis4_judgments.csv",
                "sha256": "abc",
            }
        },
    }
    cleaned = sanitize_residual_summary(raw)
    meta = cleaned["inputs"]["judgments_csv"]
    assert "path" not in meta
    assert meta["file_name"] == "axis4_judgments.csv"
    assert meta["sha256"] == "abc"


def test_load_residual_rows_rejects_duplicate_fund_group(tmp_path: Path) -> None:
    dup_csv = tmp_path / "dup.csv"
    header = (
        "운용사코드,운용사,묶음키,대표접수번호,위험등급,ETF,운용사_묶음수,"
        "있음,없음,판정불가,적용대상아님,없음비율,적합값_A,잔차_A,적합값_B,잔차_B,제외사유\n"
    )
    row = "00000001,테스트운용,같은펀드,20260929000001,2,0,2,9,1,0,0,0.1,0.1,0.0,0.1,0.0,\n"
    dup_csv.write_text(header + row + row, encoding="utf-8-sig")
    with pytest.raises(ValueError, match="중복 펀드 묶음"):
        load_residual_rows(dup_csv)


def test_verify_residual_matches_judgments_detects_mismatch_and_duplicates() -> None:
    docs = [
        {
            "rcept_no": "20260901000001",
            "axis4_met_count": 9,
            "axis4_unmet_count": 1,
            "axis4_undetermined_count": 0,
            "axis4_na_count": 0,
        }
    ]
    good = _ten_item_judgments("20260901000001", unmet_items={"3.3"})
    verify_residual_matches_judgments(docs, good)

    # 중복 항목(3.3이 2번, 3.2 누락)은 상태 합계가 같아도 거부해야 함
    dup = [row for row in good if row["item"] != "3.2"] + [
        {"rcept_no": "20260901000001", "item": "3.3", "status": "있음"}
    ]
    with pytest.raises(ValueError, match="중복"):
        verify_residual_matches_judgments(docs, dup)

    # 10항목 중 일부 누락 거부
    missing_item = [row for row in good if row["item"] != "3.1"]
    with pytest.raises(ValueError, match="항목 불일치"):
        verify_residual_matches_judgments(docs, missing_item)

    # 상태 건수 불일치 거부
    bad_status = _ten_item_judgments("20260901000001", unmet_items=set())
    with pytest.raises(ValueError, match="불일치"):
        verify_residual_matches_judgments(docs, bad_status)


def test_infer_baseline_date_uses_latest_rcept_no() -> None:
    docs = [
        {"rcept_no": "20260901000008"},
        {"rcept_no": None},
        {"rcept_no": "20260929000123"},
    ]
    assert infer_baseline_date(docs) == "2026-09-29"


def test_build_exports_roundtrip_parquet_and_path_traversal_guard(
    tmp_path: Path,
) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("pandas")
    from data_loader import _read_bytes, load_bundle

    residual_csv = tmp_path / "residual.csv"
    residual_csv.write_text(
        "운용사코드,운용사,묶음키,대표접수번호,위험등급,ETF,운용사_묶음수,"
        "있음,없음,판정불가,적용대상아님,없음비율,적합값_A,잔차_A,적합값_B,잔차_B,제외사유\n"
        "00000001,테스트운용,테스트펀드1호,20260929000001,2,0,1,9,1,0,0,0.1,0.1,0.0,0.2,-0.1,\n",
        encoding="utf-8-sig",
    )
    judg_lines = ["번호,접수번호,항목,판정값,근거절,인용문장_또는_사유"]
    for idx, item in enumerate(AXIS4_ITEM_ORDER, 1):
        status = "없음" if item == "3.3" else "있음"
        judg_lines.append(f"{idx},20260929000001,{item},{status},제2부 10절,근거 문장")
    judgments_csv = tmp_path / "axis4_judgments.csv"
    judgments_csv.write_text("\n".join(judg_lines) + "\n", encoding="utf-8-sig")

    residual_json = tmp_path / "residual.json"
    residual_json.write_text(
        json.dumps(
            {
                "groups": 1,
                "used": 1,
                "model_a": {"r2": 0.1},
                "model_b": {"r2": 0.4},
                "inputs": {"judgments_csv": {"sha256": sha256_file(judgments_csv)}},
            }
        ),
        encoding="utf-8",
    )
    sanction_csv = tmp_path / "sanction.csv"
    sanction_csv.write_text(
        "운용사,집단,문서수,없음비율_3.2,없음비율_3.3,없음비율_3.4,없음비율_4.1,"
        "없음비율_4.2,없음비율_판별 5항목,없음비율_전체 10항목\n"
        "테스트운용,대조군 후보,1,0.0,1.0,0.0,0.0,0.0,0.2,0.1\n",
        encoding="utf-8-sig",
    )

    out_root = tmp_path / "exports"
    official_path = build_exports(
        residual_csv=residual_csv,
        residual_json=residual_json,
        judgments_csv=judgments_csv,
        sanction_csv=sanction_csv,
        score_run_id="score-test-01",
        out_root=out_root,
    )
    assert official_path.exists()

    bundle = load_bundle(str(out_root))
    assert bundle.official["score_run_id"] == "score-test-01"
    assert bundle.official["baseline_date"] == "2026-09-29"
    assert len(bundle.documents) == 1
    assert len(bundle.axis4_judgments) == 10
    assert bundle.sanction_validation is not None
    assert len(bundle.sanction_validation) == 1

    with pytest.raises(ValueError, match="허용되지 않는 상대 경로"):
        _read_bytes(str(out_root), "../secret.txt")

    # 같은 score_run_id 재실행: 기존 게시 폴더를 덮어쓰지 않고 새 게시 폴더에 생성
    first_docs_rel = bundle.official["files"]["documents"]
    first_docs_bytes = (out_root / first_docs_rel).read_bytes()
    official_path_2 = build_exports(
        residual_csv=residual_csv,
        residual_json=residual_json,
        judgments_csv=judgments_csv,
        sanction_csv=sanction_csv,
        score_run_id="score-test-01",
        out_root=out_root,
    )
    bundle_2 = load_bundle(str(out_root))
    second_docs_rel = bundle_2.official["files"]["documents"]
    assert official_path_2 == official_path
    assert second_docs_rel != first_docs_rel
    assert (out_root / first_docs_rel).read_bytes() == first_docs_bytes

    # 재실행 도중 쓰기 실패 시 기존 official.json·번들 유지 및 스테이징 정리
    import build_exports as be_mod

    orig_write_json = be_mod._write_json_atomic
    calls = {"n": 0}

    def _boom_on_second(dest: Path, payload: dict) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        orig_write_json(dest, payload)

    orig_official_bytes = official_path.read_bytes()
    be_mod._write_json_atomic = _boom_on_second
    try:
        with pytest.raises(OSError, match="disk full"):
            build_exports(
                residual_csv=residual_csv,
                residual_json=residual_json,
                judgments_csv=judgments_csv,
                sanction_csv=sanction_csv,
                score_run_id="score-test-01",
                out_root=out_root,
            )
    finally:
        be_mod._write_json_atomic = orig_write_json

    assert official_path.read_bytes() == orig_official_bytes
    assert not list((out_root / "runs").glob(".staging-*"))

    # Codex 리뷰(PR #108): 요약 JSON에 입력 해시가 없으면 게시하지 않고 기존 official.json 유지
    no_hash_json = tmp_path / "residual_no_hash.json"
    no_hash_json.write_text(json.dumps({"groups": 1, "used": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="입력 해시"):
        build_exports(
            residual_csv=residual_csv,
            residual_json=no_hash_json,
            judgments_csv=judgments_csv,
            score_run_id="score-test-01",
            out_root=out_root,
        )
    assert official_path.read_bytes() == orig_official_bytes

    # CodeRabbit 리뷰(PR #126): 감사 정밀도만 주고 제재 CSV를 빼면 조용히 무시하지 않고 거부
    with pytest.raises(ValueError, match="--sanction-csv와 함께"):
        build_exports(
            residual_csv=residual_csv,
            residual_json=residual_json,
            judgments_csv=judgments_csv,
            audit_json=tmp_path / "audit.json",
            score_run_id="score-test-01",
            out_root=out_root,
        )
    assert official_path.read_bytes() == orig_official_bytes

    # Codex 리뷰(PR #108): 같은 실행을 동시에 처음 게시해 다른 빌드가 먼저 폴더를 만든 경우
    orig_write_parquet = be_mod._write_parquet
    other = out_root / "runs" / "score-race"

    def _other_build_wins(rows, dest, schema) -> None:
        if not other.exists():
            other.mkdir()
            (other / "dashboard_documents.parquet").write_bytes(b"other")
        orig_write_parquet(rows, dest, schema)

    be_mod._write_parquet = _other_build_wins
    try:
        build_exports(
            residual_csv=residual_csv,
            residual_json=residual_json,
            judgments_csv=judgments_csv,
            score_run_id="score-race",
            out_root=out_root,
        )
    finally:
        be_mod._write_parquet = orig_write_parquet
    race = load_bundle(str(out_root))
    assert race.official["files"]["documents"].startswith("runs/score-race__pub-")
    assert len(race.documents) == 1
    assert (other / "dashboard_documents.parquet").read_bytes() == b"other"


def test_apply_part_b_fills_columns_and_rejects_mismatch(tmp_path: Path) -> None:
    rows = [
        {
            "corp_code": "C1",
            "fund_key": "F1",
            "rcept_no": "20260901000001",
            "part_b_status": "PENDING",
        },
        {
            "corp_code": "C1",
            "fund_key": "F2",
            "rcept_no": "20260901000002",
            "part_b_status": "PENDING",
        },
    ]
    header = "corp_code,fund_key,rcept_no,part_b_status,axis1_raw,axis2_raw,part_b_score,part_b_percentile,part_b_residual_b,part_b_grade_5\n"
    good = tmp_path / "pb.csv"
    good.write_text(
        header
        + "C1,F1,20260901000001,OK,14.5,0.46,62.0,55.0,1.5,4\n"
        + "C1,F2,20260901000002,UNDETERMINED,,,,,,\n",
        encoding="utf-8",
    )
    out = apply_part_b(rows, good)
    assert out[0]["part_b_score"] == 62.0 and out[0]["part_b_grade_5"] == 4
    assert out[1]["part_b_status"] == "UNDETERMINED" and out[1]["part_b_score"] is None
    assert rows[0]["part_b_status"] == "PENDING"  # 입력 행은 바꾸지 않음

    wrong = tmp_path / "pb_wrong.csv"
    wrong.write_text(header + "C1,F1,20260901000009,OK,1,1,1,1,1,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="대표 문서가 다름"):
        apply_part_b(rows, wrong)


def test_app_renders_part_b_provisional_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("pandas")
    st_testing = pytest.importorskip("streamlit.testing.v1")
    from constants import PART_B_PROVISIONAL_TEXT

    residual_csv = tmp_path / "residual.csv"
    residual_csv.write_text(
        "운용사코드,운용사,묶음키,대표접수번호,위험등급,ETF,운용사_묶음수,"
        "있음,없음,판정불가,적용대상아님,없음비율,적합값_A,잔차_A,적합값_B,잔차_B,제외사유\n"
        "00000001,테스트운용,테스트펀드1호,20260929000001,2,0,1,9,1,0,0,0.1,0.1,0.0,0.2,-0.1,\n",
        encoding="utf-8-sig",
    )
    judg_lines = ["번호,접수번호,항목,판정값,근거절,인용문장_또는_사유"]
    for idx, item in enumerate(AXIS4_ITEM_ORDER, 1):
        status = "없음" if item == "3.3" else "있음"
        judg_lines.append(f"{idx},20260929000001,{item},{status},제2부 10절,근거 문장")
    judgments_csv = tmp_path / "axis4_judgments.csv"
    judgments_csv.write_text("\n".join(judg_lines) + "\n", encoding="utf-8-sig")
    residual_json = tmp_path / "residual.json"
    residual_json.write_text(
        json.dumps(
            {
                "groups": 1,
                "used": 1,
                "model_a": {"r2": 0.1},
                "model_b": {"r2": 0.4},
                "inputs": {"judgments_csv": {"sha256": sha256_file(judgments_csv)}},
            }
        ),
        encoding="utf-8",
    )
    part_b_csv = tmp_path / "part_b.csv"
    part_b_csv.write_text(
        "corp_code,fund_key,rcept_no,part_b_status,axis1_raw,axis2_raw,"
        "part_b_score,part_b_percentile,part_b_residual_b,part_b_grade_5\n"
        "00000001,테스트펀드1호,20260929000001,OK,14.5,0.46,62.0,55.0,1.5,4\n",
        encoding="utf-8-sig",
    )
    out_root = tmp_path / "exports"
    build_exports(
        residual_csv=residual_csv,
        residual_json=residual_json,
        judgments_csv=judgments_csv,
        part_b_csv=part_b_csv,
        rewrite_jsonl=_write_rewrite_jsonl(tmp_path),
        score_run_id="score-test-pb",
        out_root=out_root,
    )
    official = json.loads((out_root / "official.json").read_text(encoding="utf-8"))
    assert official["has_rewrites"] is True

    monkeypatch.setenv("DASHBOARD_DATA_ROOT", str(out_root))
    app_path = str(DASHBOARD_DIR / "app.py")
    at = st_testing.AppTest.from_file(app_path, default_timeout=30).run()
    assert not at.exception
    assert any(PART_B_PROVISIONAL_TEXT in w.value for w in at.warning)

    screen3_opt = at.sidebar.radio[0].options[2]
    at.sidebar.radio[0].set_value(screen3_opt).run()
    assert not at.exception
    assert any("쉬운 위험 설명" in m.value for m in at.markdown)
    assert not any("통과 못한 변환" in m.value for m in at.markdown)

    screen2_opt = at.sidebar.radio[0].options[1]
    at.sidebar.radio[0].set_value(screen2_opt).run()
    assert not at.exception
    assert any(PART_B_PROVISIONAL_TEXT in w.value for w in at.warning)
    assert any("부·절별 판정 요약" in h.value for h in at.markdown)
    assert not any("합류 대기" in i.value for i in at.info)


def test_sanction_summary_audit_precision(tmp_path: Path) -> None:
    rows = [
        {
            "group": "제재 있음",
            "unmet_ratio_all_10": 0.1,
            "unmet_ratio_discriminating_5": 0.2,
        },
        {
            "group": "대조군 후보",
            "unmet_ratio_all_10": 0.0,
            "unmet_ratio_discriminating_5": 0.0,
        },
    ]
    pending = build_sanction_summary(rows)
    assert pending["audit_precision_status"] == "PENDING"
    assert pending["audit_by_item"] == []

    audit_json = tmp_path / "audit.json"
    audit_json.write_text(
        json.dumps(
            {
                "status": "PROVISIONAL",
                "judge": "LLM 판정",
                "overall": {"item": "전체", "precision": 0.6},
                "by_item": [{"item": "3.3", "precision": 0.05}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    filled = build_sanction_summary(rows, load_audit_precision(audit_json))
    assert filled["audit_precision_status"] == "PROVISIONAL"
    assert filled["audit_overall"]["precision"] == 0.6
    assert filled["audit_by_item"][0]["item"] == "3.3"
    assert filled["sanctioned_managers"] == 1
    assert pending["audit_precision_status"] == "PENDING"  # 원본 요약은 바뀌지 않음

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"status": "PROVISIONAL"}), encoding="utf-8")
    with pytest.raises(ValueError, match="없는 키"):
        load_audit_precision(bad)


def _rewrite_record(rcept_no: str, text: str, *, allowed: bool) -> dict:
    return {
        "rcept_no": rcept_no,
        "part_no": 2,
        "section_no": 10,
        "section_title": "투자위험",
        "section_kind": "section_10",
        "original_excerpt": "원문 발췌",
        "simplified_text": text,
        "meaning_preserved": allowed,
        "display_allowed": allowed,
    }


def _write_rewrite_jsonl(tmp_path: Path, extra: list[dict] | None = None) -> Path:
    rows = [
        _rewrite_record("20260929000001", "쉬운 위험 설명", allowed=True),
        _rewrite_record("20260929000001", "통과 못한 변환", allowed=False),
        *(extra or []),
    ]
    path = tmp_path / "rewrite.jsonl"
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )
    return path


def test_load_rewrite_rows_keeps_only_display_allowed(tmp_path: Path) -> None:
    rows = load_rewrite_rows(_write_rewrite_jsonl(tmp_path), {"20260929000001"})
    assert [r["simplified_text"] for r in rows] == ["쉬운 위험 설명"]
    assert set(rows[0]) == {
        "rcept_no",
        "part_no",
        "section_no",
        "section_title",
        "original_excerpt",
        "simplified_text",
        "meaning_preserved",
    }

    stray = _rewrite_record("20990101000001", "대표 문서 아님", allowed=True)
    with pytest.raises(ValueError, match="대표 문서"):
        load_rewrite_rows(_write_rewrite_jsonl(tmp_path, [stray]), {"20260929000001"})
