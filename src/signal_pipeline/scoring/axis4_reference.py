"""축 4 새 문서 채점용 기준 묶음(연구용, 이슈 #140). 공식 실행의 잔차 CSV를 고정해 분포 안의 위치를 계산한다.

- 기준집단: 공식 실행(score-20261210T130234Z-ff1b) 잔차 CSV의 펀드 묶음 489개 중 회귀에 들어간 474개
- 모형 A·B: 묶음에 고정한 행으로 불러올 때마다 residual.fit_both로 다시 적합하고, 저장된 계수와 비트 단위로
  같은지 확인한다. 저장된 요약 JSON은 운용사 계수가 없고 6자리 반올림이라 쓰지 않음(12월 20일 결정)
- 백분위: 100 × (작은 개수 + 같은 개수/2) ÷ n. 새 문서는 기준집단에 넣지 않음. 없음 비율의 동점은 정수 교차곱으로 판단
- 층(위험등급, ETF) 백분위는 층 안의 서로 다른 펀드 묶음이 MIN_STRATUM_FUNDS개 이상일 때만 냄(part_b와 같은 규칙)

사용: uv run python -m signal_pipeline.scoring.axis4_reference build \\
        --residual-csv ../signal-data/exports/residual/axis4_residual__20261210.csv \\
        --score-run-id score-20261210T130234Z-ff1b --out src/signal_pipeline/scoring/reference/<파일>
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from signal_pipeline.common.storage import write_new
from signal_pipeline.scoring.part_b import MIN_STRATUM_FUNDS
from signal_pipeline.scoring.residual import (
    MET,
    STATUSES,
    UNMET,
    Fit,
    FundRow,
    fit_both,
)

VERSION = "axis4-ref-v1"
PACKAGED = "axis4_ref__score-20261210T130234Z-ff1b.json"
COUNT_COLUMNS = ("있음", "없음", "판정불가", "적용대상아님")  # residual.STATUSES 순서


@dataclass(frozen=True)
class Reference:
    meta: dict
    rows: tuple[FundRow, ...]  # 회귀에 들어간 행, 적합 순서
    a: Fit
    b: Fit
    grades: tuple[int, ...]  # 정렬. [0]이 기준 범주(residual.design과 같음)
    managers: tuple[str, ...]  # 정렬. [0]이 기준 범주


def rows_from_residual_csv(path: Path) -> list[FundRow]:
    """잔차 CSV → FundRow(파일 순서, 제외 행 포함). residual.to_csv의 역변환."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            FundRow(
                corp_code=r["운용사코드"],
                corp_name=r["운용사"],
                group_key=r["묶음키"],
                rcept_no=r["대표접수번호"],
                grade=int(r["위험등급"]) if r["위험등급"] else None,
                is_etf=r["ETF"] == "1",
                counts={s: int(r[c]) for s, c in zip(STATUSES, COUNT_COLUMNS)},
                excluded=r["제외사유"] or None,
            )
            for r in csv.DictReader(f)
        ]


def _row_json(r: FundRow) -> dict:
    return {
        "corp_code": r.corp_code,
        "corp_name": r.corp_name,
        "group_key": r.group_key,
        "rcept_no": r.rcept_no,
        "grade": r.grade,
        "is_etf": r.is_etf,
        "counts": [r.counts[s] for s in STATUSES],
        "excluded": r.excluded,
    }


def _row_from_json(d: dict) -> FundRow:
    return FundRow(
        corp_code=d["corp_code"],
        corp_name=d["corp_name"],
        group_key=d["group_key"],
        rcept_no=d["rcept_no"],
        grade=d["grade"],
        is_etf=d["is_etf"],
        counts=dict(zip(STATUSES, d["counts"])),
        excluded=d["excluded"],
    )


def _model_json(fit: Fit) -> dict:
    return {
        "columns": list(fit.names),
        "coef": [
            fit.coef[n] for n in fit.names
        ],  # json 기본 repr이라 float가 그대로 왕복됨
        "dropped_collinear": [n for n in fit.names if fit.coef[n] is None],
        "r2": fit.r2,
    }


def build_bundle(rows: list[FundRow], meta: dict) -> dict:
    used, a, b = fit_both(rows)
    return {
        "version": VERSION,
        **meta,
        "none_ratio_def": "UNMET/(MET+UNMET)",
        "used": len(used),
        "rows": [_row_json(r) for r in rows],
        "models": {"A": _model_json(a), "B": _model_json(b)},
        "strata": {"key": ["grade", "is_etf"], "min_funds": MIN_STRATUM_FUNDS},
    }


def load(path: Path | None = None) -> Reference:
    """묶음을 읽고 다시 적합한다. 저장된 계수와 하나라도 다르면 ValueError. path가 None이면 패키지 내장 묶음."""
    pkg = resources.files("signal_pipeline.scoring") / "reference" / PACKAGED
    data = json.loads(path.read_bytes() if path else pkg.read_bytes())
    if data.get("version") != VERSION:
        raise ValueError(f"기준 묶음 버전이 다름: {data.get('version')!r}")
    used, a, b = fit_both([_row_from_json(d) for d in data["rows"]])
    for name, fit in (("A", a), ("B", b)):
        if _model_json(fit) != data["models"][name]:
            raise ValueError(f"기준 묶음 모형 {name}의 계수가 다시 적합한 값과 다름")
    return Reference(
        meta={k: v for k, v in data.items() if k not in ("rows", "models")},
        rows=tuple(used),
        a=a,
        b=b,
        grades=tuple(sorted({r.grade for r in used})),
        managers=tuple(sorted({r.corp_code for r in used})),
    )


def predict(
    ref: Reference, fit: Fit, grade: int, is_etf: bool, corp_code: str | None
) -> float | None:
    """residual.design과 같은 열로 적합값을 계산한다(ols의 fitted와 같은 식이라 비트 단위로 같음).

    학습에 없던 등급이면 None. 모형 B에서 학습에 없던 운용사여도 None.
    """
    if grade not in ref.grades:
        return None
    if fit is ref.b and corp_code not in ref.managers:
        return None
    x = []
    for n in fit.names:
        if n == "절편":
            x.append(1.0)
        elif n == "ETF":
            x.append(float(is_etf))
        elif n.startswith("등급"):
            x.append(float(grade == int(n[2:])))
        else:
            x.append(float(corp_code == n.removeprefix("운용사:")))
    beta = [0.0 if fit.coef[n] is None else fit.coef[n] for n in fit.names]
    return sum(b * v for b, v in zip(beta, x))


def _mid(below: int, equal: int, n: int) -> float:
    # part_b.percentile과 같은 연산 순서라 기준집단 안의 값이면 결과가 같음. = 100*(below+equal/2)/n
    return ((below + (equal + 1) / 2) - 0.5) / n * 100


def percentile_ratio(unmet: int, judged: int, ref: list[tuple[int, int]]) -> float:
    """없음 비율 unmet/judged의 기준집단 내 백분위. 동점은 정수 교차곱으로 판단."""
    below = sum(1 for u, j in ref if u * judged < unmet * j)
    equal = sum(1 for u, j in ref if u * judged == unmet * j)
    return _mid(below, equal, len(ref))


def percentile_value(v: float, ref: list[float]) -> float:
    return _mid(sum(x < v for x in ref), sum(x == v for x in ref), len(ref))


def _ratio(r: FundRow) -> tuple[int, int]:
    return r.counts[UNMET], r.counts[MET] + r.counts[UNMET]


def _stratum(
    unmet: int, judged: int, grade: int | None, is_etf: bool, rows: list[FundRow]
) -> dict:
    out = {
        "risk_grade": grade,
        "is_etf": is_etf,
        "funds": 0,
        "percentile": None,
        "reason": None,
    }
    if grade is None:
        out["reason"] = "GRADE_UNKNOWN"
        return out
    members = [r for r in rows if r.grade == grade and r.is_etf == is_etf]
    out["funds"] = len({r.group_key for r in members})
    if out["funds"] < MIN_STRATUM_FUNDS:
        out["reason"] = f"STRATUM_UNDER_{MIN_STRATUM_FUNDS}({out['funds']})"
    else:
        out["percentile"] = percentile_ratio(
            unmet, judged, [_ratio(r) for r in members]
        )
    return out


def placement(
    met: int,
    unmet: int,
    *,
    grade: int | None,
    is_etf: bool,
    corp_code: str | None,
    ref: Reference,
) -> dict:
    """새 문서 1건의 분포 내 위치. 10항목이 모두 판정됐는지는 호출하는 쪽에서 확인한다."""
    judged = met + unmet
    if judged == 0:
        raise ValueError("있음+없음이 0이라 위치를 계산할 수 없음")
    rows = list(ref.rows)
    residual: dict = {"model_a": None, "model_b": None, "reason": None}
    if grade not in ref.grades:
        residual["reason"] = "GRADE_UNKNOWN"
    else:
        y = unmet / judged
        for key, fit in (("model_a", ref.a), ("model_b", ref.b)):
            fitted = predict(ref, fit, grade, is_etf, corp_code)
            if fitted is None:
                residual["reason"] = "MANAGER_UNKNOWN(모형 A만)"
                continue
            residual[key] = {
                "fitted": fitted,
                "residual": y - fitted,
                "residual_percentile": percentile_value(y - fitted, list(fit.residual)),
            }
    return {
        "reference": {
            "version": ref.meta["version"],
            "score_run_id": ref.meta["score_run_id"],
            "n": len(rows),
        },
        "none_ratio": {"unmet": unmet, "judged": judged, "value": unmet / judged},
        "percentile_all": percentile_ratio(unmet, judged, [_ratio(r) for r in rows]),
        "stratum": _stratum(unmet, judged, grade, is_etf, rows),
        "residual": residual,
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="잔차 CSV로 기준 묶음 JSON을 만든다")
    b.add_argument("--residual-csv", type=Path, required=True)
    b.add_argument("--score-run-id", required=True)
    b.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    summary_path = args.residual_csv.with_suffix(".json")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    meta = {
        "score_run_id": args.score_run_id,
        "residual_version": summary["version"],
        "residual_csv": {
            "name": args.residual_csv.name,
            "sha256": _sha(args.residual_csv),
        },
        "residual_json": {"name": summary_path.name, "sha256": _sha(summary_path)},
        "inputs": {k: v["sha256"] for k, v in summary["inputs"].items()},
    }
    try:
        bundle = build_bundle(rows_from_residual_csv(args.residual_csv), meta)
    except ValueError as error:
        print(f"입력 오류: {error}", file=sys.stderr)
        return 2
    write_new(
        args.out,
        (json.dumps(bundle, ensure_ascii=False, indent=1) + "\n").encode("utf-8"),
    )
    print(f"{args.out}: 묶음 {len(bundle['rows'])}개, 회귀 {bundle['used']}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
