"""파트 B v0 계산 테스트(DB 없음)."""

import csv
import hashlib
from pathlib import Path

import pytest

from signal_pipeline.scoring.part_b import (
    MIN_STRATUM_FUNDS,
    OK,
    UNDETERMINED,
    grade_5,
    percentile,
    run,
)

AXIS12_HEADER = [
    "접수번호",
    "asl_status",
    "axis2_status",
    "asl",
    "term_density",
    "unexplained_ratio",
    "axis2_raw",
]
FUND_HEADER = [
    "운용사코드",
    "운용사",
    "묶음키",
    "대표접수번호",
    "위험등급",
    "ETF",
    "제외사유",
]


def _write(path: Path, header: list[str], rows: list[list[object]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    return path


def _fixture(tmp_path: Path, n_big: int = MIN_STRATUM_FUNDS) -> tuple[Path, Path, str]:
    """등급 2 비ETF 층 n_big건(층내 백분위 대상), 등급 3 ETF 층 2건(30개 미만), 판정 불가 1건, 등급 없음 1건."""
    axis12, funds = [], []
    specs = (
        [(2, "0", "") for _ in range(n_big)]
        + [(3, "1", "")] * 2
        + [(2, "0", ""), ("", "0", "등급 없음(FOREIGN_UMBRELLA)")]
    )
    for i, (grade, etf, excl) in enumerate(specs):
        rno = f"2026090{i:07d}"
        undetermined = i == n_big + 2
        axis12.append(
            [
                rno,
                "UNDETERMINED" if undetermined else "OK",
                "UNDETERMINED" if undetermined else "OK",
                "" if undetermined else 10 + i,
                "" if undetermined else 0.01 + i / 1000,
                "" if undetermined else 0.9 - i / 1000,
                "" if undetermined else 0.45,
            ]
        )
        funds.append([f"C{i % 3}", "운용사", f"fund{i}", rno, grade, etf, excl])
    a = _write(tmp_path / "axis12.csv", AXIS12_HEADER, axis12)
    f = _write(tmp_path / "funds.csv", FUND_HEADER, funds)
    return a, f, hashlib.sha256(a.read_bytes()).hexdigest()


def test_percentile_midrank_ties() -> None:
    assert percentile([1.0, 2.0, 2.0, 3.0]) == pytest.approx([12.5, 50.0, 50.0, 87.5])


def test_grade_5_bounds() -> None:
    assert [grade_5(p) for p in (0.1, 19.9, 20.0, 99.9, 100.0)] == [1, 1, 2, 5, 5]


def test_run_scores_strata_and_residual(tmp_path: Path) -> None:
    a, f, sha = _fixture(tmp_path)
    rows, summary = run(a, f, sha)
    by = {r["fund_key"]: r for r in rows}
    n = MIN_STRATUM_FUNDS
    assert summary["funds"] == n + 4
    assert summary["undetermined"] == 1
    bad = by[f"fund{n + 2}"]
    assert bad["part_b_status"] == UNDETERMINED and bad.get("part_b_score") is None
    # 30개 층만 층내 백분위가 있고, 2건짜리 ETF 층과 등급 없음은 비어 있음
    assert by["fund0"]["part_b_percentile"] is not None
    assert by[f"fund{n}"].get("part_b_percentile") is None
    assert by[f"fund{n + 3}"].get("part_b_percentile") is None
    # 등급 없음은 점수는 있으나 잔차 회귀에서 빠짐
    assert by[f"fund{n + 3}"]["part_b_status"] == OK
    assert by[f"fund{n + 3}"].get("part_b_residual_b") is None
    assert summary["residual"]["used"] == n + 2


def test_run_rejects_sha_mismatch(tmp_path: Path) -> None:
    a, f, _ = _fixture(tmp_path)
    with pytest.raises(ValueError, match="sha256"):
        run(a, f, "0" * 64)


def test_run_rejects_missing_representative(tmp_path: Path) -> None:
    a, f, sha = _fixture(tmp_path)
    _write(f, FUND_HEADER, [["C0", "운용사", "x", "29999999999999", 2, "0", ""]])
    with pytest.raises(ValueError, match="없는 대표 문서"):
        run(a, f, sha)
