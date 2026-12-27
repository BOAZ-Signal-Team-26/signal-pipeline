"""새 투자설명서 1건의 읽기 난이도(축 1·2)를 기준 문서와 비교하고 고칠 위치를 찾는다(연구용, 이슈 #145).

- 지표 3개(평균 문장 길이, 전문용어 비율, 설명을 찾지 못한 비율)를 따로 낸다. 합산 점수와 등급은 내지 않음
- 판정하지 못한 지표는 값과 위치를 비우고 사유를 남긴다
- 위치(char_start, char_end)는 추출한 글(text.txt)의 글자 위치, page는 PDF 쪽 번호(1부터)
"""

from __future__ import annotations

import statistics
from bisect import bisect_right
from collections.abc import Mapping, Sequence

from signal_pipeline.scoring import axis12
from signal_pipeline.scoring.axis12_reference import (
    METRICS,
    MIN_COMPARED,
    Reference,
    position,
    section_key,
    section_sentences,
)

LABELS = {
    "asl": "평균 문장 길이",
    "term_density": "전문용어 비율",
    "unexplained": "설명을 찾지 못한 비율",
}
MIN_SHOWN = 10  # 문장이 이 수 이상인 절만 평균을 보여 준다
MIN_PEERS = 30  # 비교할 절이 이 수 이상일 때만 중앙값을 낸다
LONG_SENTENCE = 100  # 이 어절 수를 넘는 문장을 안내한다
QUOTE_MAX = 200
CONTEXT = 40  # 용어 앞뒤로 인용할 글자 수


def undetermined_metrics(reason: str) -> dict:
    return {m: _metric(m, None, reason, {}, None) for m in METRICS}


def _metric(
    name: str,
    value: float | None,
    reason: str | None,
    counts: Mapping,
    ref: Reference | None,
) -> dict:
    ok = value is not None and ref is not None
    return {
        "label": LABELS[name],
        "status": axis12.OK if ok else axis12.UNDETERMINED,
        "reason_code": reason,
        "value": value,
        "counts": dict(counts),
        "position": position(ref.values[name], value) if ok else None,
    }


def metrics(checked: Mapping, ref: Reference) -> dict:
    values = {
        "asl": checked["asl"],
        "term_density": checked["term_density"],
        "unexplained": checked["unexplained_ratio"],
    }
    return {
        m: _metric(
            m,
            values[m],
            checked[f"{m}_reason_code"],
            {k: checked[k] for k in METRICS[m]},
            ref,
        )
        for m in METRICS
    }


def section_length(words: Sequence[int], peers: Sequence[float]) -> dict:
    """절 하나의 문장 길이. words = 문장별 어절 수, peers = 기준 문서의 같은 절 평균 문장 길이."""
    n = len(words)
    compared = n >= MIN_COMPARED and len(peers) >= MIN_PEERS
    return {
        "sentences": n,
        "asl": sum(words) / n if n >= MIN_SHOWN else None,
        "peer_median": statistics.median(peers) if compared else None,
        "peers": len(peers),
        "long_sentences": sum(w > LONG_SENTENCE for w in words),
    }


def kept_offsets(text: str, section: Mapping, removed: Sequence) -> list[int]:
    """절에서 뺄 구간을 지운 뒤 남는 공백 아닌 글자의 원문 위치.

    띄어쓰기를 고치거나 줄을 이어 붙여도 공백 아닌 글자의 순서는 같으므로, 이 목록으로 원문 위치를 되찾는다.
    """
    offsets: list[int] = []
    pos, end = section["char_start"], section["char_end"]
    for s, e in [*axis12.merge_regions(removed), (end, end)]:
        stop = min(max(s, pos), end)
        offsets += [i for i in range(pos, stop) if not text[i].isspace()]
        pos = max(pos, min(e, end))
    return offsets


def _solid(s: str) -> str:
    return "".join(s.split())


def _location(structure: Mapping, section: Mapping, start: int | None, end: int | None):
    return {
        "section_seq": section["section_seq"],
        "char_start": start,
        "char_end": end,
        "page": None
        if start is None
        else bisect_right(structure["page_starts"], start),
    }


def long_sentences(
    text: str,
    structure: Mapping,
    section: Mapping,
    sentences: Sequence[str],
    removed: Sequence,
) -> list[dict]:
    """LONG_SENTENCE 어절을 넘는 문장과 원문 위치. 위치를 찾지 못하면 위치만 비운다."""
    offsets = kept_offsets(text, section, removed)
    stream = "".join(text[i] for i in offsets)
    found, cursor = [], 0
    for sentence in sentences:
        solid = _solid(sentence)
        at = stream.find(solid, cursor)
        if at >= 0:
            cursor = at + len(solid)
        words = len(sentence.split())
        if words <= LONG_SENTENCE:
            continue
        span = (offsets[at], offsets[cursor - 1] + 1) if at >= 0 else (None, None)
        quote = sentence if len(sentence) <= QUOTE_MAX else sentence[:QUOTE_MAX] + "…"
        found.append(
            {**_location(structure, section, *span), "words": words, "quote": quote}
        )
    return found


def term_places(
    an: axis12.Analyzer,
    text: str,
    structure: Mapping,
    section: Mapping,
    terms: frozenset[str],
    removed: Sequence,
) -> dict[str, dict]:
    """절에 나온 terms와 그 절에서 처음 나온 원문 위치·앞뒤 글."""
    texts = axis12.body_texts(text, {**structure, "sections": [section]})
    fixed = axis12.fix_spaced_runs(an.kiwi, texts.term)
    offsets = kept_offsets(text, section, removed)
    # 띄어쓰기 말고 다른 글자가 바뀌었으면 위치를 되찾을 수 없다
    same = _solid(fixed) == "".join(text[i] for i in offsets)
    solid_before = [0]
    for c in fixed:
        solid_before.append(solid_before[-1] + (not c.isspace()))
    places: dict[str, dict] = {}
    for form, tag, start, end in axis12.tokenize_lines(an.kiwi, fixed):
        if tag not in axis12.NOUN_TAGS or form not in terms or form in places:
            continue
        span, quote = (None, None), None
        if same:
            span = (offsets[solid_before[start]], offsets[solid_before[end] - 1] + 1)
            left = max(section["char_start"], span[0] - CONTEXT)
            right = min(section["char_end"], span[1] + CONTEXT)
            quote = " ".join(text[left:right].split())
        places[form] = {
            **_location(structure, section, *span),
            "term": form,
            "quote": quote,
        }
    return places


def read_document(
    text: str, structure: Mapping, an: axis12.Analyzer, ref: Reference
) -> dict:
    """추출 결과 1건 → 지표 3개, 절별 값, 고칠 위치."""
    checked = axis12.check_new_document(axis12.compute(text, structure, an), structure)
    length_ok = checked["asl_status"] == axis12.OK
    terms_ok = checked["unexplained_status"] == axis12.OK
    unexplained = frozenset(checked["unexplained_terms"] if terms_ok else ())
    regions = axis12.body_regions(text, structure)
    sections, sentences_to_fix, first_places = [], [], {}
    for s in axis12.body_sections(structure) if length_ok or terms_ok else ():
        length = None
        if length_ok:
            sentences = section_sentences(an, text, structure, s)
            key = section_key(s["part_seq"], s["source_section_no"], s["title"])
            length = section_length(
                [len(x.split()) for x in sentences], ref.peers.get(key, ())
            )
            sentences_to_fix += long_sentences(
                text, structure, s, sentences, regions.asl_removed
            )
        places = term_places(an, text, structure, s, unexplained, regions.furniture)
        first_places = places | first_places  # 먼저 나온 절의 위치를 남긴다
        sections.append(
            {
                "section_seq": s["section_seq"],
                "section": f"제{s['part_seq']}부 {s['source_section_no']}절",
                "title": s["title"],
                "length": length,
                "unexplained_terms": sorted(places) if terms_ok else None,
            }
        )
    return {
        "metrics": metrics(checked, ref),
        "note": checked["note"] or None,
        "sections": sections,
        "fix_locations": {
            "long_sentences": sentences_to_fix,
            "unexplained_terms": [first_places[t] for t in sorted(first_places)],
        },
    }
