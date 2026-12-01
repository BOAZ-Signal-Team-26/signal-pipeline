"""파트 B 가중치 민감도 분석 테스트(DB 없음)."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import pytest

from signal_pipeline.scoring.part_b import (
    MIN_STRATUM_FUNDS,
    build,
    read_axis12,
    read_funds,
)
from signal_pipeline.scoring.part_b_sensitivity import (
    _evaluate_thresholds,
    build_residual_projector,
    kendall_tau,
    run,
    spearman,
)
from signal_pipeline.scoring.residual import FundRow, design, ols

AXIS12_HEADER = [
    "접수번호",
    "asl_status",
    "axis2_status",
    "asl",
    "term_density",
    "unexplained_ratio",
    "axis2_raw",
    "term_types",
    "noun_types",
    "unexplained_terms",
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
    axis12, funds = [], []
    specs = (
        [(2, "0", "") for _ in range(n_big)]
        + [(3, "1", "")] * 2
        + [(2, "0", ""), ("", "0", "등급 없음(FOREIGN_UMBRELLA)")]
    )
    for i, (grade, etf, excl) in enumerate(specs):
        rno = f"2026090{i:07d}"
        undetermined = i == n_big + 2
        terms = "결제, 모집" if i % 2 == 0 else "결제, 모집, 유동성"
        axis12.append(
            [
                rno,
                "UNDETERMINED" if undetermined else "OK",
                "UNDETERMINED" if undetermined else "OK",
                "" if undetermined else 10.0 + (i % 7) * 0.8 + i * 0.05,
                "" if undetermined else 0.015 + (i % 5) * 0.002,
                "" if undetermined else 0.90 - (i % 6) * 0.03,
                "" if undetermined else 0.45,
                "" if undetermined else 20 + (i % 5),
                "" if undetermined else 1000,
                "" if undetermined else terms,
            ]
        )
        funds.append([f"C{i % 4}", f"운용사{i % 4}", f"fund{i}", rno, grade, etf, excl])
    a = _write(tmp_path / "axis12.csv", AXIS12_HEADER, axis12)
    f = _write(tmp_path / "funds.csv", FUND_HEADER, funds)
    return a, f, hashlib.sha256(a.read_bytes()).hexdigest()


def test_spearman_and_kendall_exact() -> None:
    assert spearman([1.0, 2.0, 3.0, 4.0], [10.0, 20.0, 30.0, 40.0]) == pytest.approx(
        1.0
    )
    assert spearman([1.0, 2.0, 3.0, 4.0], [40.0, 30.0, 20.0, 10.0]) == pytest.approx(
        -1.0
    )
    assert kendall_tau([1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0]) == pytest.approx(1.0)
    assert kendall_tau([1.0, 2.0, 3.0, 4.0], [4.0, 3.0, 2.0, 1.0]) == pytest.approx(
        -1.0
    )
    # 동점이 있는 경우에도 0으로 나누지 않음
    assert -1.0 <= kendall_tau([1.0, 1.0, 2.0, 3.0], [1.0, 2.0, 2.0, 3.0]) <= 1.0


def test_fast_residual_projector_matches_ols(tmp_path: Path) -> None:
    a, f, _ = _fixture(tmp_path)
    rows = build(read_axis12(a), read_funds(f))
    base = [r for r in rows if r["part_b_status"] == "OK"]
    used_indices, residual_fn = build_residual_projector(base)

    fund_rows = [
        FundRow(
            base[i]["corp_code"],
            "",
            base[i]["fund_key"],
            base[i]["rcept_no"],
            base[i]["risk_grade"],
            base[i]["is_etf"],
            {},
        )
        for i in used_indices
    ]
    y = [float(i * 1.7 % 10) + 20.0 for i in range(len(used_indices))]
    fit = ols(*design(fund_rows, True), y)
    fast = residual_fn(y)
    assert max(abs(u - v) for u, v in zip(fit.residual, fast)) < 1e-9


def test_run_produces_fixed_scenarios_mc_and_common_terms(tmp_path: Path) -> None:
    a, f, sha = _fixture(tmp_path)
    out = run(a, f, sha, seed=20261202, iterations=20)
    assert out["config"]["seed"] == 20261202
    assert out["config"]["iterations"] == 20
    assert out["precheck"]["ok"] == MIN_STRATUM_FUNDS + 3
    assert out["precheck"]["eligible_strata_count"] == 1

    expected_keys = {
        "axis1_0.3_axis2_0.7",
        "axis1_0.7_axis2_0.3",
        "axis2_21_0.7_22_0.3",
        "axis2_21_0.3_22_0.7",
        "flat_equal_third",
        "axis1_only",
        "axis2_only",
        "axis2_1_drop_common_50pct",
    }
    assert set(out["fixed_scenarios"].keys()) == expected_keys
    nc = out["fixed_scenarios"]["axis2_1_drop_common_50pct"]
    assert nc["skipped"] is False
    assert set(nc["common_terms"]) >= {"결제", "모집"}

    mc = out["monte_carlo"]
    assert set(mc.keys()) == {
        "part_b_score_all",
        "part_b_stratum_percentile",
        "part_b_residual_b",
    }
    assert mc["part_b_score_all"]["n"] == MIN_STRATUM_FUNDS + 3
    assert mc["part_b_stratum_percentile"]["strata_count"] == 1
    assert mc["part_b_residual_b"]["n"] == MIN_STRATUM_FUNDS + 2
    assert "policy" in out["decision"]


def test_run_is_deterministic_with_seed(tmp_path: Path) -> None:
    a, f, sha = _fixture(tmp_path)
    r1 = run(a, f, sha, seed=20261202, iterations=15)
    r2 = run(a, f, sha, seed=20261202, iterations=15)
    assert r1["monte_carlo"] == r2["monte_carlo"]
    assert r1["fixed_scenarios"] == r2["fixed_scenarios"]


def test_run_rejects_sha_mismatch(tmp_path: Path) -> None:
    a, f, _ = _fixture(tmp_path)
    with pytest.raises(ValueError, match="sha256"):
        run(a, f, "0" * 64)


def test_threshold_evaluation_pass_and_fail() -> None:
    assert _evaluate_thresholds(0.90, 0.80, 0.70)["passed"] is True
    assert _evaluate_thresholds(0.899, 0.80, 0.70)["passed"] is False
    assert _evaluate_thresholds(0.95, 0.799, 0.80)["passed"] is False
    assert _evaluate_thresholds(0.95, 0.85, 0.699)["passed"] is False
