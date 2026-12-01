"""파트 B(축 1·2 읽기 난이도) 가중치 민감도 분석(몬테카를로·고정 시나리오·잔차).

기준: Project-Management `docs/05-timeline.md` 12월 2일 PM 결정(몬테카를로 1,000회, 시드 20261202,
가중치 구간 0.25~0.75, 통과 기준 순위 상관 중앙값 0.90·하위 5% 0.80·상위 10% 유지율 70%, 결과 확인 후 미변경),
분석·리서치(민석) 가중치 제안서(고정 시나리오 7개와 평가 지표).

사용: uv run python -m signal_pipeline.scoring.part_b_sensitivity ../signal-data \\
        --axis12-csv <축 1·2 결과 CSV> \\
        --residual-csv ../signal-data/exports/residual/axis4_residual__20261129.csv
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import random
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from signal_pipeline.scoring.part_b import (
    MIN_STRATUM_FUNDS,
    OK,
    V0_SHA256,
    VERSION,
    build,
    percentile,
    read_axis12,
    read_funds,
    sha256,
)
from signal_pipeline.scoring.residual import KST, PIVOT_TOL, FundRow, design, save

MC_ITERATIONS = 1000
MC_SEED = 20261202
WEIGHT_LOW = 0.25
WEIGHT_HIGH = 0.75
PASS_RHO_MEDIAN = 0.90
PASS_RHO_P5 = 0.80
PASS_TOP10_MEDIAN = 0.70
COMMON_TERM_DOC_RATIO = 0.50
BAND_WIDTH_THRESHOLD = 20.0

SCENARIO_CSV_COLUMNS = (
    "scenario",
    "label",
    "all_spearman",
    "all_top10_retention",
    "stratum_spearman",
    "stratum_top10_retention",
    "residual_spearman",
    "residual_top10_retention",
    "note",
)


def midranks(values: list[float]) -> list[float]:
    """1부터 n까지의 평균 순위(동점은 중간 순위)를 돌려준다."""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        mid = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = mid
        i = j + 1
    return ranks


def _pearson(x: list[float], y: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    mx = sum(x) / len(x)
    my = sum(y) / len(y)
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    dx = math.sqrt(sum((a - mx) ** 2 for a in x))
    dy = math.sqrt(sum((b - my) ** 2 for b in y))
    return num / (dx * dy) if dx > 0.0 and dy > 0.0 else 0.0


def spearman(x: list[float], y: list[float]) -> float:
    """스피어만 순위 상관계수."""
    return _pearson(midranks(x), midranks(y))


def kendall_tau(x: list[float], y: list[float]) -> float:
    """동점을 보정한 켄달 타우-b 순위 상관계수."""
    n = len(x)
    if n < 2:
        return 0.0
    concordant = 0
    discordant = 0
    ties_x = 0
    ties_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]
            dy = y[i] - y[j]
            if dx == 0.0 and dy == 0.0:
                ties_x += 1
                ties_y += 1
            elif dx == 0.0:
                ties_x += 1
            elif dy == 0.0:
                ties_y += 1
            elif (dx > 0.0 and dy > 0.0) or (dx < 0.0 and dy < 0.0):
                concordant += 1
            else:
                discordant += 1
    total = n * (n - 1) // 2
    denom = math.sqrt((total - ties_x) * (total - ties_y))
    return (concordant - discordant) / denom if denom > 0.0 else 0.0


def top_k_retention(base: list[float], alt: list[float], frac: float = 0.10) -> float:
    """기준 상위 비율(기본 10%) 집합이 대안 점수에서도 상위 집합에 남는 비율."""
    n = len(base)
    if n == 0:
        return 0.0
    k = max(1, math.ceil(frac * n))
    top_base = set(sorted(range(n), key=lambda i: (-base[i], i))[:k])
    top_alt = set(sorted(range(n), key=lambda i: (-alt[i], i))[:k])
    return len(top_base & top_alt) / k


def quantile(values: list[float], q: float) -> float:
    """선형 보간 분위수(0 <= q <= 1)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def mean_abs_pct_shift(base_pct: list[float], alt_pct: list[float]) -> float:
    """백분위 점수 간 평균 절대 이동 폭."""
    if not base_pct:
        return 0.0
    return sum(abs(a - b) for a, b in zip(base_pct, alt_pct)) / len(base_pct)


def build_residual_projector(
    base: list[dict],
) -> tuple[list[int], Callable[[list[float]], list[float]]]:
    """모형 B 설계 행렬 역행렬을 한 번만 구해 고속 잔차 계산기를 반환한다."""
    used_indices = [i for i, r in enumerate(base) if r["exclude_reason"] is None]
    if not used_indices:
        raise ValueError("회귀에 들어갈 펀드 묶음이 없음")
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
    _, x = design(fund_rows, True)
    k = len(x[0])
    xtx = [[sum(row[i] * row[j] for row in x) for j in range(k)] for i in range(k)]
    aug = [xtx[i][:] + [1.0 if i == j else 0.0 for j in range(k)] for i in range(k)]
    used_cols: list[int] = []
    for col in range(k):
        row = len(used_cols)
        piv = max(range(row, k), key=lambda r: abs(aug[r][col]), default=None)
        if piv is None or abs(aug[piv][col]) < PIVOT_TOL:
            continue
        aug[row], aug[piv] = aug[piv], aug[row]
        div = aug[row][col]
        aug[row] = [v / div for v in aug[row]]
        for r in range(k):
            if r != row and aug[r][col]:
                f = aug[r][col]
                aug[r] = [v - f * w for v, w in zip(aug[r], aug[row])]
        used_cols.append(col)

    nz = [[j for j, v in enumerate(row) if v != 0.0] for row in x]
    inv_rows = [aug[r][k:] for r in range(len(used_cols))]

    def residual_fn(y_used: list[float]) -> list[float]:
        xty = [0.0] * k
        for yi, cols in zip(y_used, nz):
            for c in cols:
                xty[c] += yi
        beta = [0.0] * k
        for r_idx, col in enumerate(used_cols):
            beta[col] = sum(w * v for w, v in zip(inv_rows[r_idx], xty))
        return [yi - sum(beta[c] for c in cols) for yi, cols in zip(y_used, nz)]

    return used_indices, residual_fn


def _hierarchical_score(
    p1: list[float],
    p21: list[float],
    p22: list[float],
    w1: float,
    w21: float,
) -> list[float]:
    p2 = percentile([w21 * a + (1.0 - w21) * b for a, b in zip(p21, p22)])
    return [w1 * a + (1.0 - w1) * b for a, b in zip(p1, p2)]


def _eligible_strata(base: list[dict]) -> dict[str, list[int]]:
    grouped: dict[tuple[int | None, bool], list[int]] = {}
    for idx, row in enumerate(base):
        grouped.setdefault((row["risk_grade"], row["is_etf"]), []).append(idx)
    eligible: dict[str, list[int]] = {}
    for (grade, is_etf), idxs in sorted(
        grouped.items(),
        key=lambda kv: (kv[0][0] is None, kv[0][0] or 0, kv[0][1]),
    ):
        if grade is None:
            continue
        if len({base[i]["fund_key"] for i in idxs}) < MIN_STRATUM_FUNDS:
            continue
        label = f"{grade}등급 {'ETF' if is_etf else '공모펀드'}"
        eligible[label] = idxs
    return eligible


def _evaluate_thresholds(
    rho_median: float, rho_p5: float, top10_median: float
) -> dict[str, bool]:
    rho_med_ok = rho_median >= PASS_RHO_MEDIAN
    rho_p5_ok = rho_p5 >= PASS_RHO_P5
    top10_ok = top10_median >= PASS_TOP10_MEDIAN
    return {
        "rho_median_ge_0_90": rho_med_ok,
        "rho_p5_ge_0_80": rho_p5_ok,
        "top10_median_ge_0_70": top10_ok,
        "passed": rho_med_ok and rho_p5_ok and top10_ok,
    }


def _common_term_scenario(
    base: list[dict],
    axis12: dict[str, dict[str, str]],
) -> tuple[list[float] | None, dict]:
    required_cols = ("unexplained_terms", "term_types", "noun_types")
    sample_row = axis12[base[0]["rcept_no"]] if base else {}
    if not base or not all(col in sample_row for col in required_cols):
        return None, {
            "skipped": True,
            "reason": "입력 CSV에 unexplained_terms·term_types·noun_types 칼럼이 없음",
            "common_term_count": 0,
            "common_terms": [],
        }

    term_doc_counts: Counter[str] = Counter()
    parsed_terms: list[set[str]] = []
    numerators: list[float] = []
    denominators: list[float] = []
    for row in base:
        raw = axis12[row["rcept_no"]]
        if raw["term_types"] in ("", None) or raw["noun_types"] in ("", None):
            return None, {
                "skipped": True,
                "reason": "term_types 또는 noun_types 값이 비어 있음",
                "common_term_count": 0,
                "common_terms": [],
            }
        terms = {t.strip() for t in raw["unexplained_terms"].split(",") if t.strip()}
        parsed_terms.append(terms)
        term_doc_counts.update(terms)
        numerators.append(float(raw["term_types"]))
        denominators.append(float(raw["noun_types"]))

    threshold = len(base) * COMMON_TERM_DOC_RATIO
    common_terms = sorted(t for t, cnt in term_doc_counts.items() if cnt >= threshold)
    common_set = set(common_terms)
    adjusted_td = [
        max(0.0, num - len(terms & common_set)) / den if den > 0.0 else 0.0
        for num, den, terms in zip(numerators, denominators, parsed_terms)
    ]
    return percentile(adjusted_td), {
        "skipped": False,
        "doc_ratio_threshold": COMMON_TERM_DOC_RATIO,
        "common_term_count": len(common_terms),
        "common_terms": common_terms,
        "note": (
            "입력 CSV에 unexplained_terms 목록만 기록되어 있어, 미설명 용어 목록에서 "
            "기준집단 50% 이상 문서에 등장한 용어를 빼고 2-1 분자에서 차감한 근사 시나리오임"
        ),
    }


def _score_comparison(
    s_base: list[float],
    s_alt: list[float],
    eligible_strata: dict[str, list[int]],
    res_indices: list[int],
    r_base: list[float],
    residual_fn: Callable[[list[float]], list[float]],
) -> dict[str, dict[str, float]]:
    all_rho = spearman(s_base, s_alt)
    all_top10 = top_k_retention(s_base, s_alt)

    stratum_rhos = [
        spearman([s_base[i] for i in idxs], [s_alt[i] for i in idxs])
        for idxs in eligible_strata.values()
    ]
    stratum_tops = [
        top_k_retention([s_base[i] for i in idxs], [s_alt[i] for i in idxs])
        for idxs in eligible_strata.values()
    ]

    r_alt = residual_fn([s_alt[i] for i in res_indices])
    res_rho = spearman(r_base, r_alt)
    res_top10 = top_k_retention(r_base, r_alt)

    return {
        "all": {"spearman": round(all_rho, 6), "top10_retention": round(all_top10, 6)},
        "stratum": {
            "spearman": round(quantile(stratum_rhos, 0.5), 6),
            "top10_retention": round(quantile(stratum_tops, 0.5), 6),
        },
        "residual": {
            "spearman": round(res_rho, 6),
            "top10_retention": round(res_top10, 6),
        },
    }


def _mc_summary(
    rhos: list[float],
    tops: list[float],
    shifts: list[float],
    pct_samples: list[list[float]],
    extra: dict | None = None,
) -> dict:
    wide_count = sum(
        (quantile(doc_pcts, 0.95) - quantile(doc_pcts, 0.05)) > BAND_WIDTH_THRESHOLD
        for doc_pcts in pct_samples
    )
    rho_med = quantile(rhos, 0.5)
    rho_p5 = quantile(rhos, 0.05)
    top10_med = quantile(tops, 0.5)
    out = {
        "n": len(pct_samples),
        "rho_median": round(rho_med, 6),
        "rho_p5": round(rho_p5, 6),
        "rho_min": round(min(rhos), 6),
        "top10_median": round(top10_med, 6),
        "top10_p5": round(quantile(tops, 0.05), 6),
        "mean_abs_pct_shift_median": round(quantile(shifts, 0.5), 6),
        "band_gt_20pt_ratio": round(wide_count / len(pct_samples), 6)
        if pct_samples
        else 0.0,
        "checks": _evaluate_thresholds(rho_med, rho_p5, top10_med),
    }
    if extra:
        out.update(extra)
    return out


def _manager_means(values: list[float], groups: dict[str, list[int]]) -> list[float]:
    return [sum(values[i] for i in idxs) / len(idxs) for idxs in groups.values()]


def run(
    axis12_csv: Path,
    residual_csv: Path,
    expect_sha256: str = V0_SHA256,
    *,
    seed: int = MC_SEED,
    iterations: int = MC_ITERATIONS,
) -> dict:
    """파트 B 가중치 민감도 분석 전체를 실행하고 요약 사전을 반환한다."""
    if iterations < 1:
        raise ValueError(f"반복 횟수는 1 이상이어야 함: {iterations}")
    got_sha = sha256(axis12_csv)
    if got_sha != expect_sha256:
        raise ValueError(f"축 1·2 CSV sha256 불일치: {got_sha} (기대 {expect_sha256})")

    axis12 = read_axis12(axis12_csv)
    funds = read_funds(residual_csv)
    rows = build(axis12, funds)
    base = [r for r in rows if r["part_b_status"] == OK]
    if not base:
        raise ValueError("기준집단(OK) 문서가 없음")

    raw1 = [r["axis1_raw"] for r in base]
    raw21 = [r["axis2_1_raw"] for r in base]
    raw22 = [r["axis2_2_raw"] for r in base]
    p1 = percentile(raw1)
    p21 = percentile(raw21)
    p22 = percentile(raw22)
    p2_base = percentile([0.5 * a + 0.5 * b for a, b in zip(p21, p22)])
    s_base = [0.5 * a + 0.5 * b for a, b in zip(p1, p2_base)]
    s_base_pct = percentile(s_base)

    eligible_strata = _eligible_strata(base)
    res_indices, residual_fn = build_residual_projector(base)
    r_base = residual_fn([s_base[i] for i in res_indices])
    r_base_pct = percentile(r_base)

    # 사전 점검과 실제 영향력
    tie_1_count = sum(v >= 1.0 - 1e-12 for v in raw22)
    precheck = {
        "funds": len(rows),
        "ok": len(base),
        "undetermined": len(rows) - len(base),
        "residual_used": len(res_indices),
        "eligible_strata_count": len(eligible_strata),
        "eligible_strata_funds": sum(len(v) for v in eligible_strata.values()),
        "strata_sizes": {k: len(v) for k, v in eligible_strata.items()},
        "axis2_2_tie_1_count": tie_1_count,
        "axis2_2_tie_1_ratio": round(tie_1_count / len(base), 6),
        "raw_spearman": {
            "axis1_vs_2_1": round(spearman(raw1, raw21), 6),
            "axis1_vs_2_2": round(spearman(raw1, raw22), 6),
            "axis2_1_vs_2_2": round(spearman(raw21, raw22), 6),
        },
        "baseline_effective_r2": {
            "axis1_pct_vs_part_b": round(_pearson(p1, s_base) ** 2, 6),
            "axis2_pct_vs_part_b": round(_pearson(p2_base, s_base) ** 2, 6),
        },
    }

    # 고정 시나리오 7개 + 2-1 흔한 용어 제외 시나리오
    fixed_specs: list[tuple[str, str, list[float]]] = [
        (
            "axis1_0.3_axis2_0.7",
            "축 1 : 축 2 = 0.3 : 0.7",
            _hierarchical_score(p1, p21, p22, 0.3, 0.5),
        ),
        (
            "axis1_0.7_axis2_0.3",
            "축 1 : 축 2 = 0.7 : 0.3",
            _hierarchical_score(p1, p21, p22, 0.7, 0.5),
        ),
        (
            "axis2_21_0.7_22_0.3",
            "축 2 내부 2-1 : 2-2 = 0.7 : 0.3",
            _hierarchical_score(p1, p21, p22, 0.5, 0.7),
        ),
        (
            "axis2_21_0.3_22_0.7",
            "축 2 내부 2-1 : 2-2 = 0.3 : 0.7",
            _hierarchical_score(p1, p21, p22, 0.5, 0.3),
        ),
        (
            "flat_equal_third",
            "평면 동일 가중(1/3 · 1/3 · 1/3, 축 2 재백분위 없음)",
            [(a + b + c) / 3.0 for a, b, c in zip(p1, p21, p22)],
        ),
        ("axis1_only", "축 1만(평균 문장 길이 백분위)", list(p1)),
        ("axis2_only", "축 2만(용어 부담 백분위)", list(p2_base)),
    ]
    scenarios: dict[str, dict] = {}
    for key, label, s_alt in fixed_specs:
        scenarios[key] = {
            "label": label,
            "skipped": False,
            "note": "",
            **_score_comparison(
                s_base, s_alt, eligible_strata, res_indices, r_base, residual_fn
            ),
        }

    p21_nc, nc_meta = _common_term_scenario(base, axis12)
    if p21_nc is None:
        scenarios["axis2_1_drop_common_50pct"] = {
            "label": "2-1에서 50% 이상 문서 공통 용어 제외",
            **nc_meta,
        }
    else:
        s_nc = _hierarchical_score(p1, p21_nc, p22, 0.5, 0.5)
        scenarios["axis2_1_drop_common_50pct"] = {
            "label": "2-1에서 50% 이상 문서 공통 용어 제외",
            **nc_meta,
            **_score_comparison(
                s_base, s_nc, eligible_strata, res_indices, r_base, residual_fn
            ),
        }

    # 몬테카를로 1,000회
    rng = random.Random(seed)
    draws = [
        (rng.uniform(WEIGHT_LOW, WEIGHT_HIGH), rng.uniform(WEIGHT_LOW, WEIGHT_HIGH))
        for _ in range(iterations)
    ]

    all_rhos: list[float] = []
    all_tops: list[float] = []
    all_shifts: list[float] = []
    all_pct_samples: list[list[float]] = [[] for _ in range(len(base))]
    mgr_groups: dict[str, list[int]] = {}
    for idx, row in enumerate(base):
        mgr_groups.setdefault(row["corp_code"], []).append(idx)
    mgr_base = _manager_means(s_base, mgr_groups)
    mgr_taus: list[float] = []

    stratum_med_rhos: list[float] = []
    stratum_med_tops: list[float] = []
    stratum_med_shifts: list[float] = []
    stratum_base_pcts = {
        label: percentile([s_base[i] for i in idxs])
        for label, idxs in eligible_strata.items()
    }
    stratum_pct_samples: dict[str, list[list[float]]] = {
        label: [[] for _ in idxs] for label, idxs in eligible_strata.items()
    }
    per_stratum_rhos: dict[str, list[float]] = {label: [] for label in eligible_strata}
    per_stratum_tops: dict[str, list[float]] = {label: [] for label in eligible_strata}

    res_rhos: list[float] = []
    res_tops: list[float] = []
    res_shifts: list[float] = []
    res_pct_samples: list[list[float]] = [[] for _ in range(len(res_indices))]

    for w1, w21 in draws:
        s_alt = _hierarchical_score(p1, p21, p22, w1, w21)
        s_alt_pct = percentile(s_alt)
        all_rhos.append(spearman(s_base, s_alt))
        all_tops.append(top_k_retention(s_base, s_alt))
        all_shifts.append(mean_abs_pct_shift(s_base_pct, s_alt_pct))
        for idx, p_val in enumerate(s_alt_pct):
            all_pct_samples[idx].append(p_val)
        mgr_taus.append(kendall_tau(mgr_base, _manager_means(s_alt, mgr_groups)))

        cur_sr: list[float] = []
        cur_st: list[float] = []
        cur_ss: list[float] = []
        for label, idxs in eligible_strata.items():
            sub_base = [s_base[i] for i in idxs]
            sub_alt = [s_alt[i] for i in idxs]
            sub_rho = spearman(sub_base, sub_alt)
            sub_top = top_k_retention(sub_base, sub_alt)
            sub_pct = percentile(sub_alt)
            cur_sr.append(sub_rho)
            cur_st.append(sub_top)
            cur_ss.append(mean_abs_pct_shift(stratum_base_pcts[label], sub_pct))
            per_stratum_rhos[label].append(sub_rho)
            per_stratum_tops[label].append(sub_top)
            for pos, p_val in enumerate(sub_pct):
                stratum_pct_samples[label][pos].append(p_val)
        stratum_med_rhos.append(quantile(cur_sr, 0.5))
        stratum_med_tops.append(quantile(cur_st, 0.5))
        stratum_med_shifts.append(quantile(cur_ss, 0.5))

        r_alt = residual_fn([s_alt[i] for i in res_indices])
        r_alt_pct = percentile(r_alt)
        res_rhos.append(spearman(r_base, r_alt))
        res_tops.append(top_k_retention(r_base, r_alt))
        res_shifts.append(mean_abs_pct_shift(r_base_pct, r_alt_pct))
        for pos, p_val in enumerate(r_alt_pct):
            res_pct_samples[pos].append(p_val)

    flat_stratum_samples = [
        samples for label in eligible_strata for samples in stratum_pct_samples[label]
    ]
    by_stratum = {
        label: {
            "n": len(idxs),
            "rho_median": round(quantile(per_stratum_rhos[label], 0.5), 6),
            "rho_p5": round(quantile(per_stratum_rhos[label], 0.05), 6),
            "top10_median": round(quantile(per_stratum_tops[label], 0.5), 6),
        }
        for label, idxs in eligible_strata.items()
    }

    mc_all = _mc_summary(
        all_rhos,
        all_tops,
        all_shifts,
        all_pct_samples,
        {"manager_tau_median": round(quantile(mgr_taus, 0.5), 6)},
    )
    mc_stratum = _mc_summary(
        stratum_med_rhos,
        stratum_med_tops,
        stratum_med_shifts,
        flat_stratum_samples,
        {"strata_count": len(eligible_strata), "by_stratum": by_stratum},
    )
    mc_residual = _mc_summary(res_rhos, res_tops, res_shifts, res_pct_samples)

    score_passed = mc_all["checks"]["passed"] and mc_stratum["checks"]["passed"]
    residual_passed = mc_residual["checks"]["passed"]
    policy = (
        "동일 가중 확정"
        if score_passed
        else "v0 잠정, 기준 미달이므로 축별 점수 함께 표시와 5단계 등급 적용"
    )

    return {
        "version": VERSION,
        "config": {
            "iterations": iterations,
            "seed": seed,
            "weight_range": [WEIGHT_LOW, WEIGHT_HIGH],
            "thresholds": {
                "rho_median": PASS_RHO_MEDIAN,
                "rho_p5": PASS_RHO_P5,
                "top10_median": PASS_TOP10_MEDIAN,
            },
        },
        "precheck": precheck,
        "monte_carlo": {
            "part_b_score_all": mc_all,
            "part_b_stratum_percentile": mc_stratum,
            "part_b_residual_b": mc_residual,
        },
        "fixed_scenarios": scenarios,
        "decision": {
            "passed": score_passed,
            "residual_passed": residual_passed,
            "policy": policy,
        },
        "inputs": {
            "axis12_csv": {"path": str(axis12_csv), "sha256": got_sha},
            "residual_csv": {"path": str(residual_csv), "sha256": sha256(residual_csv)},
        },
    }


def to_csv(summary: dict) -> bytes:
    """고정 시나리오별 민감도 결과표를 UTF-8 CSV 바이트로 변환한다."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(SCENARIO_CSV_COLUMNS)
    for key, item in summary["fixed_scenarios"].items():
        if item.get("skipped"):
            writer.writerow(
                [key, item["label"], "", "", "", "", "", "", item.get("reason", "")]
            )
            continue
        writer.writerow(
            [
                key,
                item["label"],
                f"{item['all']['spearman']:.6f}",
                f"{item['all']['top10_retention']:.6f}",
                f"{item['stratum']['spearman']:.6f}",
                f"{item['stratum']['top10_retention']:.6f}",
                f"{item['residual']['spearman']:.6f}",
                f"{item['residual']['top10_retention']:.6f}",
                item.get("note", ""),
            ]
        )
    return buf.getvalue().encode("utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("data_root", type=Path, help="signal-data 루트")
    ap.add_argument("--axis12-csv", type=Path, required=True)
    ap.add_argument("--residual-csv", type=Path, required=True)
    ap.add_argument(
        "--expect-sha256",
        default=V0_SHA256,
        help="축 1·2 CSV sha256(v1 교체 때만 바꿈)",
    )
    ap.add_argument("--seed", type=int, default=MC_SEED)
    ap.add_argument("--iterations", type=int, default=MC_ITERATIONS)
    args = ap.parse_args()
    try:
        summary = run(
            args.axis12_csv,
            args.residual_csv,
            args.expect_sha256,
            seed=args.seed,
            iterations=args.iterations,
        )
    except ValueError as error:
        print(f"입력 오류: {error}", file=sys.stderr)
        return 2

    stem = (
        args.data_root
        / "exports"
        / "part_b"
        / f"part_b_sensitivity_{VERSION}__{datetime.now(KST):%Y%m%d}"
    )
    stem.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    save(stem, to_csv(summary), text.encode("utf-8"))
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
