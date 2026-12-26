"""축 4 기준 묶음(이슈 #140 완료 조건 1: 다시 적합한 모형 A·B가 메모리 적합값과 정확히, 공식 CSV와 6자리까지 일치)."""

import json
import os
from pathlib import Path

import pytest

from signal_pipeline.scoring import axis4_reference as R
from signal_pipeline.scoring.part_b import percentile as part_b_percentile
from signal_pipeline.scoring.residual import (
    MET,
    STATUSES,
    UNMET,
    FundRow,
    fit_both,
    to_csv,
)

RAW_ROOT = os.environ.get("RAW_ROOT")
OFFICIAL_CSV = "exports/residual/axis4_residual__20261210.csv"


@pytest.fixture(scope="module")
def ref():
    return R.load()


def test_packaged_bundle_refits_exactly(ref):
    assert len(ref.rows) == 474
    assert ref.meta["score_run_id"] == "score-20261210T130234Z-ff1b"
    assert len(ref.managers) == 35


def test_predict_bit_identical_to_ols_fitted(ref):
    for fit in (ref.a, ref.b):
        for i, r in enumerate(ref.rows):
            assert R.predict(ref, fit, r.grade, r.is_etf, r.corp_code) == fit.fitted[i]


def test_tampered_coefficient_rejected(tmp_path):
    pkg = Path(R.__file__).parent / "reference" / R.PACKAGED
    data = json.loads(pkg.read_text(encoding="utf-8"))
    data["models"]["B"]["coef"][0] += 1e-12
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="모형 B"):
        R.load(bad)


def test_unknown_manager_gives_model_a_only(ref):
    p = R.placement(10, 0, grade=2, is_etf=False, corp_code="NOPE", ref=ref)
    assert p["residual"]["model_a"] is not None
    assert p["residual"]["model_b"] is None
    assert p["residual"]["reason"].startswith("MANAGER_UNKNOWN")


def test_unknown_grade_gives_no_residual_or_stratum(ref):
    p = R.placement(10, 0, grade=None, is_etf=False, corp_code=None, ref=ref)
    assert p["residual"] == {
        "model_a": None,
        "model_b": None,
        "reason": "GRADE_UNKNOWN",
    }
    assert p["stratum"]["reason"] == "GRADE_UNKNOWN"


def test_zero_denominator_refused(ref):
    with pytest.raises(ValueError):
        R.placement(0, 0, grade=2, is_etf=False, corp_code=None, ref=ref)


def test_percentile_zero_ratio(ref):
    zeros = sum(1 for r in ref.rows if r.counts[UNMET] == 0)
    assert zeros == 298
    p = R.placement(10, 0, grade=2, is_etf=False, corp_code=None, ref=ref)
    assert p["percentile_all"] == pytest.approx(100 * (zeros / 2) / 474)


def test_ratio_ties_by_integer_counts():
    ref = [(1, 10), (2, 20), (1, 9), (0, 10)]
    # 2/20 = 1/10 동점 2개, 0/10 하나가 아래
    assert R.percentile_ratio(1, 10, ref) == pytest.approx(100 * (1 + 2 / 2) / 4)
    assert R.percentile_ratio(3, 30, ref) == R.percentile_ratio(1, 10, ref)


def test_percentile_extremes():
    assert R.percentile_ratio(0, 5, [(1, 10)]) == 0.0
    assert R.percentile_ratio(9, 10, [(0, 10), (1, 10), (3, 10)]) == 100.0


def test_matches_part_b_for_members(ref):
    ratios = [R._ratio(r) for r in ref.rows]
    expected = part_b_percentile([u / j for u, j in ratios])
    for (u, j), e in zip(ratios, expected):
        assert R.percentile_ratio(u, j, ratios) == pytest.approx(e, abs=1e-12)


def _row(i: int, key: str) -> FundRow:
    return FundRow(
        "C", "운용사", key, f"R{i}", 3, False, {s: 0 for s in STATUSES} | {MET: 10}
    )


@pytest.mark.parametrize(
    ("rows", "keys", "has"), [(29, 29, False), (30, 30, True), (30, 29, False)]
)
def test_stratum_min_distinct_funds(rows, keys, has):
    members = [_row(i, f"K{i % keys}") for i in range(rows)]
    s = R._stratum(0, 10, 3, False, members)
    assert (s["percentile"] is not None) == has
    assert s["funds"] == keys


@pytest.mark.skipif(not RAW_ROOT, reason="RAW_ROOT 없음(로컬 signal-data 필요)")
def test_bundle_matches_official_csv_bytes():
    path = Path(RAW_ROOT) / OFFICIAL_CSV
    rows = R.rows_from_residual_csv(path)
    used, a, b = fit_both(rows)
    assert to_csv(rows, used, a, b) == path.read_bytes()
    assert R.load().meta["residual_csv"]["sha256"] == R._sha(path)
