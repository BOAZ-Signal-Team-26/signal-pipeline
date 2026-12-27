"""축 1·2 새 문서 채점용 기준 파일(연구용, 이슈 #145). 새 문서의 값이 기준 문서 안에서 어디쯤인지 계산한다.

- 기준 문서: v0 기준집단 486건을 현재 파서(prep-9)로 다시 계산하고, 새 문서 검사를 통과한 문서만 남긴 것(485건).
  v0 결과와 점수는 바꾸지 않는다. v0은 prep-8 추출 결과로 계산해 이 파일과 별개다
- 값은 분자와 분모(정수)로 저장한다. 위치 = 새 문서보다 값이 작은 기준 문서 수 ÷ 기준 문서 수 × 100
- 700선 파일 sha256, Kiwi 버전, 파서 버전이 기준 파일을 만들 때와 다르면 비교할 수 없으므로 읽을 때 멈춘다

사용: uv run python -m signal_pipeline.scoring.axis12_reference build ../signal-data \\
        --residual-csv ../signal-data/exports/residual/axis4_residual__20261129.csv \\
        --terms <700선 단어목록 CSV> --kiwi-dict <Kiwi 등록 단어 파일> \\
        --out src/signal_pipeline/scoring/reference/<파일>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from importlib import metadata, resources
from pathlib import Path

from signal_pipeline.common.storage import write_new
from signal_pipeline.parsing.extract import parser_version
from signal_pipeline.scoring import axis12, part_b

VERSION = "axis12-ref-v1"
PACKAGED = "axis12_ref__pdfplumber-0.11_prep-9.json"
PACKAGED_SHA256 = "2ff5b892aa7f0b96944962edf302cf9905861c0ceb8b446d029a5e6efeb7988f"
# 지표 → (분자, 분모). 키 이름은 axis12.RESULT_KEYS와 같다
METRICS = {
    "asl": ("words", "sentences"),
    "term_density": ("term_types", "noun_types"),
    "unexplained": ("unexplained_types", "hard_term_types"),
}
TIE = 1e-9  # 차이가 이 값 이하면 같은 값으로 본다
MIN_COMPARED = 40  # 문장이 이 수 이상인 절만 다른 문서의 같은 절과 비교한다


@dataclass(frozen=True)
class Reference:
    meta: dict
    values: Mapping[str, Sequence[float]]  # 지표 → 정렬된 값
    peers: Mapping[str, Sequence[float]]  # 절 묶음 → 문서별 평균 문장 길이

    @property
    def n(self) -> int:
        return len(self.values["asl"])


def position(base: Sequence[float], x: float) -> dict:
    """정렬된 기준값 중 x보다 작은 문서의 비율(%)과 x와 값이 같은 문서 수."""
    below, upto = bisect_left(base, x - TIE), bisect_right(base, x + TIE)
    return {
        "above_pct": below / len(base) * 100,
        "same": upto - below,
        "reference_n": len(base),
    }


def section_key(part: int, number: str, title: str) -> str:
    """비교할 절의 묶음. 번호마다 제목이 같은 자리는 번호로, 섞여 있는 자리는 제목으로 묶는다."""
    n = int(number)
    if part in (1, 2) or (part == 3 and n <= 2) or (part == 5 and n <= 4):
        return f"{part}|{n}"
    title = re.sub(r"^\s*\d+[.\-)]?\s*(\d+[.)])?", "", title)
    name = re.split(r"[:(]", re.sub(r"[\s·ㆍᆞ∙・,]", "", title))[0]
    return f"{part}|{name}"


def section_sentences(
    an: axis12.Analyzer, text: str, structure: Mapping, section: Mapping
) -> list[str]:
    """본문 절 하나의 문장. 축 1과 같은 규칙으로 자른다."""
    texts = axis12.body_texts(text, {**structure, "sections": [section]})
    return axis12.split_sentences(an.kiwi, axis12.fix_spaced_runs(an.kiwi, texts.asl))


def environment() -> dict:
    """기준 파일을 만들 때와 같아야 비교할 수 있는 조건."""
    return {
        "parser_version": parser_version(),
        "terms_sha256": axis12.TERMS_SHA256,
        "kiwi_dict_sha256": axis12.KIWI_DICT_SHA256,
        "kiwipiepy": metadata.version("kiwipiepy"),
        "kiwipiepy_model": metadata.version("kiwipiepy_model"),
    }


def from_bundle(data: Mapping) -> Reference:
    if data.get("version") != VERSION:
        raise ValueError(f"기준 파일 버전이 다름: {data.get('version')!r}")
    now = environment()
    if data["environment"] != now:
        raise ValueError(
            f"기준 파일을 만든 조건과 다름: {data['environment']} / 현재 {now}"
        )
    return Reference(
        meta={k: v for k, v in data.items() if k not in ("rows", "peers")},
        values={
            m: sorted(r[a] / r[b] for r in data["rows"])
            for m, (a, b) in METRICS.items()
        },
        peers={k: [w / n for w, n in v] for k, v in data["peers"].items()},
    )


def load() -> Reference:
    """저장소에 넣어 둔 기준 파일. 내용이 바뀌었거나 만든 조건이 다르면 ValueError."""
    raw = (
        resources.files("signal_pipeline.scoring") / "reference" / PACKAGED
    ).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PACKAGED_SHA256:
        raise ValueError("축 1·2 기준 파일의 sha256이 다름")
    return from_bundle(json.loads(raw))


# ---- 기준 파일 만들기 ----

_analyzer: axis12.Analyzer | None = None


def _start_worker(terms: Path, kiwi_dict: Path) -> None:
    global _analyzer
    _analyzer = axis12.load_analyzer(terms, kiwi_dict)


def _measure(job: tuple[str, Path]) -> dict | None:
    """기준 문서 1건의 분자·분모와 절별 (어절 수, 문장 수). 새 문서 검사를 통과하지 못하면 None."""
    rcept_no, folder = job
    text, structure = axis12.read_document(folder)
    result = axis12.check_new_document(
        axis12.compute(text, structure, _analyzer), structure
    )
    if any(result[f"{m}_status"] != axis12.OK for m in METRICS):
        return None
    peers = []
    for s in axis12.body_sections(structure):
        words = [
            len(x.split()) for x in section_sentences(_analyzer, text, structure, s)
        ]
        if len(words) >= MIN_COMPARED:
            key = section_key(s["part_seq"], s["source_section_no"], s["title"])
            peers.append((key, sum(words), len(words)))
    counts = {k: result[k] for pair in METRICS.values() for k in pair}
    return {"row": {"rcept_no": rcept_no, **counts}, "peers": peers}


def build(data_root: Path, residual_csv: Path, terms: Path, kiwi_dict: Path) -> dict:
    v0 = data_root / axis12.V0_CSV
    axis12.check_sha256(v0, part_b.V0_SHA256)
    funds = part_b.build(part_b.read_axis12(v0), part_b.read_funds(residual_csv))
    keys = sorted(
        axis12.SAME_PDF.get(r["rcept_no"], r["rcept_no"])
        for r in funds
        if r["part_b_status"] == part_b.OK
    )
    folders = {
        json.loads(p.read_text(encoding="utf-8"))["source_key"]: p.parent
        for p in data_root.glob(f"derived/*/{parser_version()}/structure.json")
    }
    missing = [k for k in keys if k not in folders]
    if missing or len(keys) != len(set(keys)):
        raise ValueError(f"추출 결과가 없거나 접수번호가 겹침: {missing}")
    with ProcessPoolExecutor(
        initializer=_start_worker, initargs=(terms, kiwi_dict)
    ) as pool:
        measured = list(pool.map(_measure, [(k, folders[k]) for k in keys]))
    peers: dict[str, list] = defaultdict(list)
    for m in filter(None, measured):
        for key, words, sentences in m["peers"]:
            peers[key].append([words, sentences])
    return {
        "version": VERSION,
        "environment": environment(),
        "inputs": {
            v0.name: axis12.sha256(v0),
            residual_csv.name: axis12.sha256(residual_csv),
        },
        "excluded": [k for k, m in zip(keys, measured) if m is None],
        "rows": [m["row"] for m in measured if m],
        "peers": dict(sorted(peers.items())),
    }


def dump(bundle: Mapping) -> bytes:
    """줄마다 문서 하나 또는 절 묶음 하나가 오게 쓴다."""
    head = {k: v for k, v in bundle.items() if k not in ("rows", "peers")}
    lines = [
        f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},"
        for k, v in head.items()
    ]
    rows = ",\n".join(f"  {json.dumps(r)}" for r in bundle["rows"])
    peers = ",\n".join(
        f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, separators=(',', ':'))}"
        for k, v in bundle["peers"].items()
    )
    body = "\n".join(lines)
    return f'{{\n{body}\n "rows": [\n{rows}\n ],\n "peers": {{\n{peers}\n }}\n}}\n'.encode()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="추출 결과로 기준 파일을 만든다")
    b.add_argument("data_root", type=Path)
    b.add_argument("--residual-csv", type=Path, required=True)
    b.add_argument("--terms", type=Path, required=True)
    b.add_argument("--kiwi-dict", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    try:
        axis12.load_analyzer(args.terms, args.kiwi_dict)  # 작업자를 띄우기 전에 확인
        raw = dump(build(args.data_root, args.residual_csv, args.terms, args.kiwi_dict))
        from_bundle(json.loads(raw))
        write_new(args.out, raw)
    except (OSError, ValueError) as error:
        print(f"입력 오류: {error}", file=sys.stderr)
        return 2
    print(f"{args.out}: sha256 {hashlib.sha256(raw).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
