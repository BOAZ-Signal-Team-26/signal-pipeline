"""파트 B(축 1·2 읽기 난이도) v0 점수·층내 백분위·5단계 등급·모형 B 잔차.

기준: Project-Management `docs/05-timeline.md` 12월 2일 PM 결정(파트 B v0 고정과 v1 교체 규칙),
분석·리서치(민석) 가중치 제안(계층형 동일 가중), 이 저장소 `scoring/residual.py`(모형 B 설계).

- 입력 1: 축 1·2 결과 CSV(v0 = 데이터 사이언스(다빈) 11월 25일 노트북 결과, prep-8). sha256이 다르면 멈춤.
  v1이 오면 `--expect-sha256`만 바꿔 같은 계산을 다시 돌린다
- 입력 2: 축 4 잔차 CSV(`residual.py` 출력). 펀드 묶음별 대표 접수번호·운용사·위험등급·ETF를 여기서 읽는다
- 지표 방향: 세 원지표(축 1 평균 문장 길이, 2-1 전문용어 밀도, 2-2 설명 안 한 비율) 모두 클수록 읽기 어려움
- 합산: 각 지표를 기준집단 백분위로 바꾼 뒤 축 2 = 2-1 ½ + 2-2 ½을 다시 백분위로 바꾸고,
  파트 B 점수 = 축 1 ½ + 축 2 ½. 기준집단은 축 1·2가 OK인 대표 문서
- 층내 백분위: 층 = 위험등급 × ETF. 층의 고유 펀드가 30개 미만이면 비움
- 5단계 등급: 기준집단 백분위를 20점 구간으로 나눔. 5 = 가장 읽기 어려움
- 잔차: 파트 B 점수를 모형 B(위험등급 + ETF + 운용사 고정효과)로 회귀. 등급 없음·대표 문서 동률·축 1·2 판정 불가는 뺌
  (축 4 전용 제외 사유 「있음+없음 0」은 쓰지 않음)

사용: uv run python -m signal_pipeline.scoring.part_b ../signal-data \\
        --axis12-csv <축 1·2 결과 CSV> \\
        --residual-csv ../signal-data/exports/residual/axis4_residual__20261129.csv
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import datetime
from pathlib import Path

from signal_pipeline.scoring.residual import KST, FundRow, design, ols, save

VERSION = "part-b-v0"
V0_SHA256 = "a5f66ea8dd3689711b42548582a8d031ec9602be23a05130a3caad6b7da0dd87"
MIN_STRATUM_FUNDS = 30
OK = "OK"
UNDETERMINED = "UNDETERMINED"
# 축 4 잔차 CSV의 제외 사유 중 파트 B에도 해당하는 것(묶음·등급 문제). 「있음+없음 0」은 축 4 전용
SHARED_EXCLUSIONS = ("등급 없음", "대표 문서 동률")

CSV_COLUMNS = (
    "rcept_no", "corp_code", "fund_key", "risk_grade", "is_etf", "part_b_status",
    "axis1_raw", "axis2_1_raw", "axis2_2_raw", "axis2_raw",
    "axis1_pct", "axis2_pct", "part_b_score", "part_b_pct_all", "part_b_percentile",
    "part_b_grade_5", "part_b_fitted_b", "part_b_residual_b", "exclude_reason",
)  # fmt: skip


def percentile(values: list[float]) -> list[float]:
    """중간 순위 백분위(0~100). 동점은 평균 순위. 클수록 큰 값."""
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
    return [(r - 0.5) / n * 100 for r in ranks]


def grade_5(pct: float) -> int:
    return min(5, int(pct // 20) + 1)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_axis12(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = {r["접수번호"].strip(): r for r in csv.DictReader(fh)}
    if not rows:
        raise ValueError(f"축 1·2 CSV가 비어 있음: {path}")
    return rows


def read_funds(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        funds = list(csv.DictReader(fh))
    if not funds:
        raise ValueError(f"축 4 잔차 CSV가 비어 있음: {path}")
    return funds


def _float(v: str | None) -> float | None:
    return float(v) if v not in (None, "") else None


def build(axis12: dict[str, dict[str, str]], funds: list[dict[str, str]]) -> list[dict]:
    """대표 문서마다 한 행. 대표 접수번호가 축 1·2 CSV에 없으면 멈춤."""
    missing = [f["대표접수번호"] for f in funds if f["대표접수번호"] not in axis12]
    if missing:
        raise ValueError(f"축 1·2 CSV에 없는 대표 문서 {len(missing)}건: {missing[:5]}")
    rows = []
    for f in funds:
        a = axis12[f["대표접수번호"]]
        ok = a["asl_status"] == OK and a["axis2_status"] == OK
        shared = next(
            (e for e in SHARED_EXCLUSIONS if f["제외사유"].startswith(e)), None
        )
        reason = "축 1·2 판정 불가" if not ok else (f["제외사유"] if shared else None)
        rows.append({
            "rcept_no": f["대표접수번호"], "corp_code": f["운용사코드"], "fund_key": f["묶음키"],
            "risk_grade": int(f["위험등급"]) if f["위험등급"] else None,
            "is_etf": f["ETF"] == "1",
            "part_b_status": OK if ok else UNDETERMINED,
            "axis1_raw": _float(a["asl"]) if ok else None,
            "axis2_1_raw": _float(a["term_density"]) if ok else None,
            "axis2_2_raw": _float(a["unexplained_ratio"]) if ok else None,
            "axis2_raw": _float(a["axis2_raw"]) if ok else None,
            "exclude_reason": reason,
        })  # fmt: skip
    return rows


def score(rows: list[dict]) -> None:
    """기준집단(OK 행)에 점수·백분위·등급 키를 더한다."""
    base = [r for r in rows if r["part_b_status"] == OK]
    p1 = percentile([r["axis1_raw"] for r in base])
    p21 = percentile([r["axis2_1_raw"] for r in base])
    p22 = percentile([r["axis2_2_raw"] for r in base])
    p2 = percentile([(a + b) / 2 for a, b in zip(p21, p22)])
    s = [(a + b) / 2 for a, b in zip(p1, p2)]
    pall = percentile(s)
    for r, a, b, v, pa in zip(base, p1, p2, s, pall):
        r.update(
            axis1_pct=a,
            axis2_pct=b,
            part_b_score=v,
            part_b_pct_all=pa,
            part_b_grade_5=grade_5(pa),
        )
    strata: dict[tuple, list[dict]] = {}
    for r in base:
        strata.setdefault((r["risk_grade"], r["is_etf"]), []).append(r)
    for key, members in strata.items():
        if key[0] is None or len({m["fund_key"] for m in members}) < MIN_STRATUM_FUNDS:
            continue
        for m, p in zip(members, percentile([m["part_b_score"] for m in members])):
            m["part_b_percentile"] = p


def fit_residual(rows: list[dict]) -> dict:
    used = [r for r in rows if r["part_b_status"] == OK and r["exclude_reason"] is None]
    if not used:
        raise ValueError("회귀에 들어갈 펀드 묶음이 없음")
    fund_rows = [
        FundRow(
            r["corp_code"],
            "",
            r["fund_key"],
            r["rcept_no"],
            r["risk_grade"],
            r["is_etf"],
            {},
        )
        for r in used
    ]
    fit = ols(*design(fund_rows, True), [r["part_b_score"] for r in used])
    for r, fv, e in zip(used, fit.fitted, fit.residual):
        r.update(part_b_fitted_b=fv, part_b_residual_b=e)
    return {"used": len(used), "r2_b": round(fit.r2, 6)}


def to_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for r in rows:
        w.writerow(
            ""
            if r.get(c) is None
            else f"{r[c]:.6f}"
            if isinstance(r[c], float)
            else r[c]
            for c in CSV_COLUMNS
        )
    return buf.getvalue().encode("utf-8")


def run(
    axis12_csv: Path, residual_csv: Path, expect_sha256: str
) -> tuple[list[dict], dict]:
    got = sha256(axis12_csv)
    if got != expect_sha256:
        raise ValueError(f"축 1·2 CSV sha256 불일치: {got} (기대 {expect_sha256})")
    rows = build(read_axis12(axis12_csv), read_funds(residual_csv))
    score(rows)
    fit = fit_residual(rows)
    summary = {
        "version": VERSION,
        "funds": len(rows),
        "ok": sum(r["part_b_status"] == OK for r in rows),
        "undetermined": sum(r["part_b_status"] == UNDETERMINED for r in rows),
        "with_stratum_percentile": sum(
            r.get("part_b_percentile") is not None for r in rows
        ),
        "residual": fit,
        "inputs": {
            "axis12_csv": {"path": str(axis12_csv), "sha256": got},
            "residual_csv": {"path": str(residual_csv), "sha256": sha256(residual_csv)},
        },
    }
    return rows, summary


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
    args = ap.parse_args()
    try:
        rows, summary = run(args.axis12_csv, args.residual_csv, args.expect_sha256)
    except ValueError as error:
        print(f"입력 오류: {error}", file=sys.stderr)
        return 2
    stem = (
        args.data_root
        / "exports"
        / "part_b"
        / f"part_b_{VERSION}__{datetime.now(KST):%Y%m%d}"
    )
    stem.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=1)
    save(stem, to_csv(rows), text.encode("utf-8"))
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
