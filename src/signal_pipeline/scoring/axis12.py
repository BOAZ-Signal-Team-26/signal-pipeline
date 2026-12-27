"""축 1·2 원지표(평균 문장 길이, 2-1 전문용어 밀도, 2-2 설명 안 한 비율) 계산과 v0 대조.

기준: 데이터 사이언스(다빈) 11월 25일 노트북(v0 504건), docs/scoring-and-population.md
「축 1·2 원지표 계산 규칙」. 계산 규칙은 노트북과 같게 둔다. 규칙을 바꾸면 v0 분포와 비교할 수 없다.

- 입력: 추출 결과 text.txt(글)와 structure.json(절·부·표·쪽 머리글 위치), 700선 파일 2개
- 700선 파일은 공개 저장소에 두지 않는다. 경로를 인자로 받고 sha256이 다르면 멈춘다
- `compute`는 v0과 같은 규칙만 쓴다. 새 문서에만 적용하는 검사는 `check_new_document`로 따로 부른다

사용(v0 대조. 불일치가 있으면 종료 코드 1, 입력 오류는 2. 아무것도 저장하지 않음):
  uv run python -m signal_pipeline.scoring.axis12 ../signal-data \\
        --terms <700선 단어목록 CSV> --kiwi-dict <Kiwi 등록 단어 파일>
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from kiwipiepy import Kiwi

from signal_pipeline.scoring.part_b import (
    OK,
    UNDETERMINED,
    V0_SHA256,
    read_axis12,
    sha256,
)

# Notion에서 받은 사본의 값. 원본과 같은지는 데이터 사이언스(다빈) 확인 전
TERMS_SHA256 = "f016314f3020918d78b256ba69ec738090b001501dc2b52dd6e460af2713c8a0"
KIWI_DICT_SHA256 = "884ded8884c625f820382519b3b6dff36860b8a4f4d490649916d1c20923a585"
KIWI_MODEL_TYPE = "cong"
ENGLISH_CLASS = "영문·약어"
NOUN_TAGS = {"NNG", "NNP"}
FIXED_WINDOW = 1000  # 고정 길이 2-1의 토막 크기(어절)

TABLE_SPLIT_FAILED = "TABLE_SPLIT_FAILED"
ZERO_DENOMINATOR = "ZERO_DENOMINATOR"
HEADINGS_NOT_FOUND = "HEADINGS_NOT_FOUND"
SOURCE_SECTION_MISSING = "SOURCE_SECTION_MISSING"
# 부 범위 중 계산에 들어가지 않은 비율이 이 값보다 크면 본문 누락으로 본다(새 문서에만 적용).
# 실측: v0 문서 중 20260901000055가 83.1%, 다음으로 큰 문서가 2.2%. 12월 26일 PM 확정
MAX_UNCOVERED_PART_RATIO = 0.10

# 숫자 1~3자리만 있는 줄(「13」, 「- 13 -」)
NUMBER_ONLY_LINE = re.compile(r"^[ \t]*-?[ \t]*\d{1,3}[ \t]*-?[ \t]*$", re.MULTILINE)
# 한글 한 글자가 공백을 사이에 두고 3개 이상 이어진 부분(「보 수 를 지 급」)
SPACED_RUN = re.compile(r"(?<!\S)[가-힣](?:[ \t]+[가-힣](?!\S)){2,}")
LINE_START_MARK = re.compile(r"^(?:[가-하]\.|\d{1,2}\.|○|[-·•※]|\(\d+\)|주\d*\))\s")
MID_LINE_MARK = re.compile(r"(?<=\s)(?=(?:[가-하]\.|\d{1,2}\.|○)\s)")
SENTENCE_END = re.compile(r"(?:다|요|음|함|임|됨)\.\s*$|[.?!]\s*$")
# 맨 뒤 용어 목록 제목(「[붙임 1] 용어풀이」, 「[참고] 펀드용어의 정리」, 「정의된 용어해설」)
GLOSSARY_HEADING = re.compile(
    r"^[ \t\x0c]*(?:[\[［(<]?\s*(?:참\s*고|붙\s*임|부\s*록)\s*(?:[0-9IVXⅠ-Ⅻ]+)?\s*[\]］)>]?\s*[-–:]?\s*)?"
    r"(?:정의된\s*)?(?:펀\s*드\s*)?"
    r"용\s*어\s*(?:의\s*)?(?:풀\s*이|정\s*리|정\s*의|설\s*명|해\s*설)[ \t]*$",
    re.MULTILINE,
)
GLOSSARY_ENTRY = re.compile(r"^[ \t\x0c]*(\S(?:.*?\S)?)(?:[ \t]{2,}|$)")
DEFINED_BY_RAN = re.compile(r"^[\"”'’」』)\]]*\s*(?:이란|란)(?:\s|,|$)")
SAYS_ENDING = re.compile(r"말(?:한다|합니다|함|하며|하고)\s*[.)」]*\s*$")
SUBJECT_PARTICLES = {"은", "는", "이", "가", "이란", "란"}

Region = tuple[int, int]
Token = tuple[str, str, int, int]  # 단어, 품사, 시작, 끝(글 기준 글자 위치)


# ---- 700선 파일과 Kiwi ----


@dataclass(frozen=True)
class Analyzer:
    kiwi: Kiwi
    terms: frozenset[str]
    english_terms: frozenset[str]


def check_sha256(path: Path, expected: str) -> None:
    got = sha256(path)
    if got != expected:
        raise ValueError(f"{path} sha256 불일치: {got} (기대 {expected})")


def load_analyzer(
    terms_csv: Path,
    kiwi_dict: Path,
    terms_sha256: str = TERMS_SHA256,
    kiwi_dict_sha256: str = KIWI_DICT_SHA256,
) -> Analyzer:
    check_sha256(terms_csv, terms_sha256)
    check_sha256(kiwi_dict, kiwi_dict_sha256)
    kiwi = Kiwi(typos=None)
    if kiwi.model_type != KIWI_MODEL_TYPE:
        raise ValueError(
            f"Kiwi 모델 종류 불일치: {kiwi.model_type} (기대 {KIWI_MODEL_TYPE})"
        )
    kiwi.load_user_dictionary(str(kiwi_dict))
    with terms_csv.open(encoding="utf-8-sig", newline="") as fh:
        rows = [
            (r["용어(붙임)"], r["분류"] == ENGLISH_CLASS) for r in csv.DictReader(fh)
        ]
    return Analyzer(
        kiwi,
        frozenset(term for term, english in rows if not english),
        frozenset(term for term, english in rows if english),
    )


# ---- 본문 자르기 ----


def merge_regions(regions: Iterable[Region]) -> list[Region]:
    """겹치거나 맞닿은 구간을 하나로 합친다."""
    merged: list[Region] = []
    for s, e in sorted(regions):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def missed_page_numbers(
    text: str, page_starts: Sequence[int], furniture: Sequence[Region]
) -> list[Region]:
    """파서가 표시하지 않은 쪽 번호: 숫자만 있고 그 뒤로 쪽 끝까지 쪽 머리글 말고 다른 글자가 없는 줄.

    파서가 이미 쪽 번호를 표시한 쪽은 보지 않는다.
    """
    merged = merge_regions(furniture)
    pages_done = {
        bisect.bisect_right(page_starts, a)
        for a, b in furniture
        if NUMBER_ONLY_LINE.fullmatch(text[a:b].strip("\n"))
    }
    found = []
    for m in NUMBER_ONLY_LINE.finditer(text):
        s, e = m.span()
        if any(a <= s and e <= b for a, b in merged):
            continue
        page = bisect.bisect_right(page_starts, s)
        if page in pages_done:
            continue
        page_end = page_starts[page] if page < len(page_starts) else len(text)
        if not cut_text(text, [(e, page_end)], merged).strip():
            found.append((s, e))
    return found


def cut_text(text: str, ranges: Iterable[Region], remove: Iterable[Region]) -> str:
    """범위만 남기고 뺄 구간을 지운다. 지운 자리와 범위 끝에 줄바꿈을 넣어 앞뒤 어절이 붙지 않게 한다."""
    removed = merge_regions(remove)
    pieces = []
    for start, end in ranges:
        pos = start
        for s, e in removed:
            if e <= pos or s >= end:
                continue
            pieces += [text[pos : max(pos, s)], "\n"]
            pos = max(pos, e)
        pieces += [text[pos:end], "\n"]
    return "".join(pieces)


def body_sections(structure: Mapping) -> list[Mapping]:
    """위치가 있는 본문 절. 경계를 찾지 못한 절은 위치가 없어 뺀다."""
    return [
        s
        for s in structure["sections"]
        if s["section_kind"] == "body" and s["char_start"] is not None
    ]


@dataclass(frozen=True)
class BodyTexts:
    source: str  # sections, parts, 없음
    asl: str = ""  # 문장 없는 표·쪽 머리글·쪽 번호·절 제목 제외
    asl_comparison: str = ""  # 표 전부·쪽 머리글·쪽 번호·절 제목 제외
    term: str = ""  # 쪽 머리글·쪽 번호만 제외


@dataclass(frozen=True)
class BodyRegions:
    """본문 범위와 뺄 구간. 위치는 모두 text.txt 기준 글자 위치."""

    source: str  # sections, parts, 없음
    ranges: Sequence[Region] = ()
    furniture: Sequence[Region] = ()  # 쪽 머리글·쪽 번호
    titles: Sequence[Region] = ()
    tables: Sequence[Region] = ()
    tables_without_sentences: Sequence[Region] = ()

    @property
    def asl_removed(self) -> list[Region]:
        return [*self.tables_without_sentences, *self.furniture, *self.titles]


def body_regions(text: str, structure: Mapping) -> BodyRegions:
    sections, parts = body_sections(structure), structure["parts"]
    if sections:
        source = "sections"
        ranges = [(s["char_start"], s["char_end"]) for s in sections]
    elif parts:
        # 절 위치가 없으면 첫 부 시작부터 마지막 부 끝까지를 본문으로 본다. 절 제목 줄은 빼지 못한다
        source = "parts"
        ranges = [(parts[0]["char_start"], parts[-1]["char_end"])]
    else:
        return BodyRegions("없음")
    titles = [
        (s["title_char_start"], s["title_char_end"])
        for s in sections
        if s["title_char_start"] is not None
    ]
    blocks = structure["blocks"]
    furniture = [
        (b["char_start"], b["char_end"])
        for b in blocks
        if b["kind"] == "page_furniture"
    ]
    furniture += missed_page_numbers(text, structure["page_starts"], furniture)
    tables = [b for b in blocks if b["kind"] == "table"]
    return BodyRegions(
        source,
        ranges,
        furniture,
        titles,
        tables=[(b["char_start"], b["char_end"]) for b in tables],
        tables_without_sentences=[
            (b["char_start"], b["char_end"]) for b in tables if not b["has_sentences"]
        ],
    )


def body_texts(text: str, structure: Mapping) -> BodyTexts:
    r = body_regions(text, structure)
    if r.source == "없음":
        return BodyTexts(r.source)
    return BodyTexts(
        r.source,
        asl=cut_text(text, r.ranges, r.asl_removed),
        asl_comparison=cut_text(text, r.ranges, [*r.tables, *r.furniture, *r.titles]),
        term=cut_text(text, r.ranges, r.furniture),
    )


# ---- 문장 나누기와 평균 문장 길이 ----


def fix_spaced_runs(kiwi: Kiwi, text: str) -> str:
    """한 글자씩 띄어진 부분만 붙인 뒤 Kiwi로 다시 띄어 쓴다."""
    return SPACED_RUN.sub(lambda m: kiwi.space(re.sub(r"\s+", "", m.group(0))), text)


def split_units(text: str) -> list[str]:
    """빈 줄, 목록 기호, 문장 끝에서 끊고 나머지 줄은 이어 붙인다."""
    units: list[str] = []
    current: list[str] = []
    for raw in text.split("\n"):
        line = raw.strip()
        starts_new = not line or (
            current
            and (LINE_START_MARK.match(line) or SENTENCE_END.search(current[-1]))
        )
        if starts_new and current:
            units.append(" ".join(current))
            current = []
        if line:
            current.append(line)
    if current:
        units.append(" ".join(current))
    return [
        part.strip()
        for unit in units
        for part in MID_LINE_MARK.split(unit)
        if part.strip()
    ]


def split_sentences(kiwi: Kiwi, text: str) -> list[str]:
    return [
        s.text.strip()
        for sents in kiwi.split_into_sents(split_units(text))
        for s in sents
        if s.text.strip()
    ]


def sentence_length(kiwi: Kiwi, text: str) -> dict:
    """평균 문장 길이 = 공백 기준 어절 수 ÷ 문장 수."""
    words = [len(s.split()) for s in split_sentences(kiwi, text)]
    return {
        "asl": sum(words) / len(words) if words else None,
        "sentences": len(words),
        "words": sum(words),
        "max_sentence_words": max(words, default=None),
    }


# ---- 2-1 전문용어 밀도 ----


def merge_suffixes(tokens: Iterable, offset: int = 0) -> list[Token]:
    """명사 바로 뒤 접미사(XSN)를 붙여 한 단어로 만든다(수익 + 률 → 수익률)."""
    out: list[Token] = []
    for t in tokens:
        start, end = offset + t.start, offset + t.start + t.len
        if t.tag == "XSN" and out and out[-1][1] in NOUN_TAGS and out[-1][3] == start:
            form, tag, first, _ = out[-1]
            out[-1] = (form + t.form, tag, first, end)
        else:
            out.append((t.form, t.tag, start, end))
    return out


def tokenize_lines(kiwi: Kiwi, text: str) -> list[Token]:
    tokens: list[Token] = []
    offset = 0
    lines = text.split("\n")
    for line, line_tokens in zip(lines, kiwi.tokenize(lines)):
        tokens += merge_suffixes(line_tokens, offset)
        offset += len(line) + 1
    return tokens


def noun_types(tokens: Iterable[Token]) -> set[str]:
    return {form for form, tag, _, _ in tokens if tag in NOUN_TAGS}


def fixed_length_density(
    text: str, tokens: Sequence[Token], terms: frozenset[str], window: int
) -> float | None:
    """window 어절씩 자른 토막마다 2-1을 구해 평균한다. 마지막 짧은 토막은 뺀다."""
    word_starts = [m.start() for m in re.finditer(r"\S+", text)]
    chunks: list[list[Token]] = [[] for _ in range(len(word_starts) // window)]
    for token in tokens:
        chunk = (bisect.bisect_right(word_starts, token[2]) - 1) // window
        if 0 <= chunk < len(chunks):
            chunks[chunk].append(token)
    nouns = [n for n in map(noun_types, chunks) if n]
    return sum(len(n & terms) / len(n) for n in nouns) / len(nouns) if nouns else None


def term_density(an: Analyzer, text: str, tokens: Sequence[Token]) -> dict:
    """2-1 = 700선 단어 종류 수 ÷ 명사 종류 수. 영문 약어는 출현 수만 센다."""
    nouns = noun_types(tokens)
    hard = nouns & an.terms
    unclassified = Counter(
        form for form, tag, _, _ in tokens if tag in NOUN_TAGS and form not in an.terms
    )
    return {
        "term_types": len(hard),
        "noun_types": len(nouns),
        "term_density": len(hard) / len(nouns) if nouns else None,
        "term_density_1000": fixed_length_density(text, tokens, an.terms, FIXED_WINDOW),
        "unclassified_types": len(unclassified),
        "unclassified_top": [w for w, _ in unclassified.most_common(10)],
        "one_char_noun_types": sum(len(w) == 1 for w in nouns),
        "english_term_count": sum(form in an.english_terms for form, *_ in tokens),
    }


# ---- 2-2 설명 안 한 비율 ----


def glossary_entries(text: str) -> set[str] | None:
    """마지막 용어 목록 제목부터 글 끝까지, 줄 맨 앞 칸의 단어. 제목이 없으면 None."""
    headings = list(GLOSSARY_HEADING.finditer(text))
    if not headings:
        return None
    entries = set()
    for line in text[headings[-1].end() :].split("\n"):
        if m := GLOSSARY_ENTRY.match(line):
            entry = re.sub(r"\(.*?\)|\s", "", m.group(1))
            entry = re.sub(r"(?:이란|란)$", "", entry)
            if 0 < len(entry) <= 20:
                entries.add(entry)
    return entries


def defined_terms(
    sentence: str, tokens: Sequence[Token], terms: frozenset[str]
) -> set[str]:
    """이 문장에서 설명한 700선 단어. 「~을 말한다」는 주어 자리 첫 단어 하나만 인정한다."""
    found = set()
    says = bool(SAYS_ENDING.search(sentence))
    for i, (form, tag, _, end) in enumerate(tokens):
        if tag not in NOUN_TAGS or form not in terms:
            continue
        if DEFINED_BY_RAN.match(sentence[end:]):
            found.add(form)
        elif (
            says
            and i + 1 < len(tokens)
            and tokens[i + 1][0] in SUBJECT_PARTICLES
            and tokens[i + 1][2] == end
        ):
            found.add(form)
            says = False
    return found


def unexplained(an: Analyzer, text: str, hard_terms: set[str]) -> dict:
    """2-2 = 처음 나온 문장, 바로 다음 문장, 용어 목록 어디에서도 설명하지 않은 단어 종류의 비율."""
    sentences = split_sentences(an.kiwi, text)
    first_seen: dict[str, int] = {}
    defined_at: list[set[str]] = []
    for i, (sentence, raw) in enumerate(zip(sentences, an.kiwi.tokenize(sentences))):
        tokens = merge_suffixes(raw)
        for form in noun_types(tokens) & hard_terms:
            first_seen.setdefault(form, i)
        defined_at.append(defined_terms(sentence, tokens, an.terms))
    # 문장 단위로 나누면 Kiwi가 품사를 다르게 붙이기도 한다. 그때는 글자로 처음 나온 문장을 찾는다
    for term in hard_terms - set(first_seen):
        first_seen[term] = next(
            (i for i, s in enumerate(sentences) if term in re.sub(r"\s", "", s)),
            len(sentences) - 1,
        )
    entries = glossary_entries(text)
    missing = sorted(
        term
        for term, i in first_seen.items()
        if not any(term in d for d in defined_at[i : i + 2])
        and term not in (entries or ())
    )
    return {
        "hard_term_types": len(hard_terms),
        "unexplained_types": len(missing),
        "unexplained_ratio": len(missing) / len(hard_terms) if hard_terms else None,
        "has_glossary": entries is not None,
        "unexplained_terms": missing,
    }


# ---- 문서 1건 ----

# 키 이름은 v0 CSV의 칼럼 이름과 같다. term_density_reason_code, axis2_reason_code만 추가
RESULT_KEYS = (
    "body_source", "note",
    "asl_status", "asl_reason_code", "asl", "asl_comparison",
    "sentences", "words", "max_sentence_words",
    "term_density_status", "term_density_reason_code", "term_types", "noun_types",
    "term_density", "term_density_1000", "unclassified_types", "unclassified_top",
    "one_char_noun_types", "english_term_count",
    "unexplained_status", "unexplained_reason_code", "hard_term_types",
    "unexplained_types", "unexplained_ratio", "has_glossary", "unexplained_terms",
    "axis2_status", "axis2_reason_code", "axis2_raw",
)  # fmt: skip
METRICS = ("asl", "term_density", "unexplained", "axis2")
PARTS_NOTE = "절 제목 줄 미제외(절 위치 없음)"


def not_computed(body_source: str, note: str, reason: str | None) -> dict:
    return {
        **dict.fromkeys(RESULT_KEYS),
        "body_source": body_source,
        "note": note,
        **{f"{m}_status": UNDETERMINED for m in METRICS},
        **{f"{m}_reason_code": reason for m in METRICS},
    }


def compute(text: str, structure: Mapping, an: Analyzer) -> dict:
    """문서 1건의 축 1·2 원지표. v0과 같은 규칙만 쓴다."""
    texts = body_texts(text, structure)
    if texts.source == "없음":
        return not_computed("없음", "body 절·부 모두 없음", HEADINGS_NOT_FOUND)
    result = {
        **dict.fromkeys(RESULT_KEYS),
        "body_source": texts.source,
        "note": PARTS_NOTE if texts.source == "parts" else "",
    }
    if structure["table_split_status"] == "OK":
        comparison = sentence_length(
            an.kiwi, fix_spaced_runs(an.kiwi, texts.asl_comparison)
        )
        result |= sentence_length(an.kiwi, fix_spaced_runs(an.kiwi, texts.asl))
        result |= {"asl_status": OK, "asl_comparison": comparison["asl"]}
    else:
        result |= {"asl_status": UNDETERMINED, "asl_reason_code": TABLE_SPLIT_FAILED}

    term_text = fix_spaced_runs(an.kiwi, texts.term)
    tokens = tokenize_lines(an.kiwi, term_text)
    hard_terms = noun_types(tokens) & an.terms
    result |= term_density(an, term_text, tokens) | {"term_density_status": OK}
    result |= unexplained(an, term_text, hard_terms)
    if hard_terms:
        result |= {
            "unexplained_status": OK,
            "axis2_status": OK,
            "axis2_raw": (result["term_density"] + result["unexplained_ratio"]) / 2,
        }
    else:
        result |= {
            "unexplained_status": UNDETERMINED,
            "unexplained_reason_code": ZERO_DENOMINATOR,
            "axis2_status": UNDETERMINED,
            "axis2_reason_code": ZERO_DENOMINATOR,
        }
    return result


# ---- 새 문서에만 적용하는 검사 ----

# 표제를 못 읽은 부는 누락 비율의 분모에서도 빠지므로 따로 확인한다. v0 입력 중 부가 있는 499개는 모두 제1부·제2부가 있다
REQUIRED_PARTS = {1, 2}


def uncovered_part_ratio(structure: Mapping) -> float | None:
    """부 범위 중 계산에 들어간 본문 절에 들지 않은 비율. 부 정보가 없으면 None."""
    parts, sections = structure["parts"], body_sections(structure)
    total = sum(p["char_end"] - p["char_start"] for p in parts)
    if not total:
        return None
    if not sections:
        return 0.0  # 부 전체를 본문으로 계산하므로 빠진 곳이 없다
    covered = sum(
        max(0, min(end, p["char_end"]) - max(start, p["char_start"]))
        for start, end in merge_regions(
            (s["char_start"], s["char_end"]) for s in sections
        )
        for p in parts
    )
    return 1 - covered / total


def check_new_document(result: Mapping, structure: Mapping) -> dict:
    """새 문서 검사를 적용한 새 결과. 판정 불가인 지표는 값을 비우고 분자·분모는 남긴다.

    - 부 정보가 없으면 본문 누락을 확인할 수 없어 전부 판정 불가(HEADINGS_NOT_FOUND)
    - 제1부나 제2부를 찾지 못했거나, 본문 절에 들지 않은 비율이 기준보다 크면
      전부 판정 불가(SOURCE_SECTION_MISSING)
    - 문장·명사·700선 용어가 0개면 그 수를 분모로 쓰는 지표가 판정 불가(ZERO_DENOMINATOR)
    - 2-1과 2-2 중 하나라도 판정 불가면 축 2도 판정 불가
    v0 결과에는 적용하지 않는다.
    """
    ratio = uncovered_part_ratio(structure)
    found_parts = {p["part_seq"] for p in structure["parts"]}
    if ratio is None:
        whole = HEADINGS_NOT_FOUND
    elif not REQUIRED_PARTS <= found_parts or ratio > MAX_UNCOVERED_PART_RATIO:
        whole = SOURCE_SECTION_MISSING
    else:
        whole = None
    denominators = {
        "asl": "sentences",
        "term_density": "noun_types",
        "unexplained": "hard_term_types",
    }
    reasons = {
        m: whole
        or result[f"{m}_reason_code"]
        or (None if result[denominator] else ZERO_DENOMINATOR)
        for m, denominator in denominators.items()
    }
    reasons["axis2"] = reasons["term_density"] or reasons["unexplained"]
    values = {
        "asl": ("asl", "asl_comparison"),
        "term_density": ("term_density", "term_density_1000"),
        "unexplained": ("unexplained_ratio",),
        "axis2": ("axis2_raw",),
    }
    checked = dict(result)
    for metric, reason in reasons.items():
        if reason:
            checked |= dict.fromkeys(values[metric])
            checked |= {
                f"{metric}_status": UNDETERMINED,
                f"{metric}_reason_code": reason,
            }
    return checked


# ---- 파일 읽기와 v0 대조 ----

PARSER_VERSION = "pdfplumber-0.11_prep-8"
V0_CSV = Path("exports/axis12/axis12_result__20261125_v0.csv")
V0_LABEL_COLUMNS = {"접수번호", "보고서명"}  # 계산값이 아닌 칼럼
RATIO_COLUMNS = {
    "asl", "asl_comparison", "term_density", "term_density_1000",
    "unexplained_ratio", "axis2_raw",
}  # fmt: skip
COUNT_COLUMNS = {
    "sentences", "words", "max_sentence_words", "term_types", "noun_types",
    "unclassified_types", "one_char_noun_types", "english_term_count",
    "hard_term_types", "unexplained_types",
}  # fmt: skip
RATIO_TOLERANCE = 1e-9
# v0이 계산하지 않은 4건. 사유 코드는 v0에서 비어 있다
V0_NOT_COMPUTED = {
    **dict.fromkeys(
        ("20260903000270", "20260911000012"),
        (
            "제외",
            "간이투자설명서만 담긴 PDF(부·절 없음). 10월 12일 다빈 결정. 사유 코드 미결",
        ),
    ),
    **dict.fromkeys(
        ("20260921000061", "20260922000056"),
        ("없음", "본문 PDF 없음(prep-8 documents 폴더에 파일 없음). 사유 코드 미결"),
    ),
}
# PDF가 같아 추출 폴더 하나를 함께 쓰는 문서: 접수번호 → 폴더에 적힌 접수번호
SAME_PDF = {"20260918000389": "20260918000190"}


def read_document(folder: Path) -> tuple[str, dict]:
    text = (folder / "text.txt").read_text(encoding="utf-8")
    return text, json.loads((folder / "structure.json").read_text(encoding="utf-8"))


def find_folders(data_root: Path) -> dict[str, Path]:
    """접수번호 → 추출 결과 폴더."""
    return {
        json.loads(p.read_text(encoding="utf-8"))["source_key"]: p.parent
        for p in data_root.glob(f"derived/*/{PARSER_VERSION}/structure.json")
    }


def column_diff(column: str, v0: str, value: object) -> float | None:
    """v0 CSV 값과 계산값의 차이. 수가 아니면 같을 때 0, 다르면 None."""
    if column in RATIO_COLUMNS | COUNT_COLUMNS and v0 != "" and value is not None:
        return abs(float(v0) - value)
    if isinstance(value, list):
        value = ", ".join(value)
    return 0.0 if v0 == ("" if value is None else str(value)) else None


def compare(v0: Mapping[str, Mapping], results: Mapping[str, Mapping]) -> dict:
    """칼럼 → {mismatch: 불일치 접수번호 목록, max_diff: 수 칼럼의 최대 차이}."""
    columns = [c for c in next(iter(v0.values())) if c not in V0_LABEL_COLUMNS]
    unknown = set(columns) - set(RESULT_KEYS)
    if unknown:
        raise ValueError(f"계산하지 않는 v0 칼럼: {sorted(unknown)}")
    report = {}
    for c in columns:
        limit = RATIO_TOLERANCE if c in RATIO_COLUMNS else 0.0
        diffs = {r: column_diff(c, v0[r][c], results[r][c]) for r in results}
        report[c] = {
            "mismatch": [r for r, d in diffs.items() if d is None or not d <= limit],
            "max_diff": max((d for d in diffs.values() if d is not None), default=0.0),
        }
    return report


_worker: Analyzer | None = None


def _init_worker(terms: Path, kiwi_dict: Path) -> None:
    global _worker
    _worker = load_analyzer(terms, kiwi_dict)


def _run_folder(folder: Path) -> tuple[dict, dict]:
    text, structure = read_document(folder)
    result = compute(text, structure, _worker)
    return result, check_new_document(result, structure)


def main() -> int:
    ap = argparse.ArgumentParser(description="축 1·2 원지표를 다시 계산해 v0과 대조")
    ap.add_argument("data_root", type=Path, help="signal-data 루트(읽기만 함)")
    ap.add_argument("--terms", type=Path, required=True, help="700선 단어목록 CSV")
    ap.add_argument("--kiwi-dict", type=Path, required=True, help="Kiwi 등록 단어 파일")
    ap.add_argument("--limit", type=int, help="v0 앞에서부터 문서 N건만")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    try:
        check_sha256(args.terms, TERMS_SHA256)
        check_sha256(args.kiwi_dict, KIWI_DICT_SHA256)
        check_sha256(args.data_root / V0_CSV, V0_SHA256)
        v0 = read_axis12(args.data_root / V0_CSV)
        ids = list(v0)[: args.limit]
        folders = find_folders(args.data_root)
        # 간이투자설명서 2건도 새 문서 검사 건수에는 넣는다
        keys = [k for k in (SAME_PDF.get(r, r) for r in ids) if k in folders]
        keys = list(dict.fromkeys(keys))
        missing = [
            r
            for r in ids
            if r not in V0_NOT_COMPUTED and SAME_PDF.get(r, r) not in folders
        ]
        if missing:
            raise ValueError(f"추출 결과가 없는 문서 {len(missing)}건: {missing[:5]}")
    except (ValueError, OSError) as error:
        print(f"입력 오류: {error}", file=sys.stderr)
        return 2

    done = {}
    with ProcessPoolExecutor(
        args.workers, initializer=_init_worker, initargs=(args.terms, args.kiwi_dict)
    ) as pool:
        for key, pair in zip(keys, pool.map(_run_folder, [folders[k] for k in keys])):
            done[key] = pair
            if len(done) % 50 == 0:
                print(f"{len(done)}/{len(keys)}", file=sys.stderr, flush=True)

    results = {
        r: not_computed(*V0_NOT_COMPUTED[r], None)
        if r in V0_NOT_COMPUTED
        else done[SAME_PDF.get(r, r)][0]
        for r in ids
    }
    report = compare(v0, results)
    print(f"v0 대조 {len(results)}건(추출 결과 {len(keys)}개)")
    for column, r in report.items():
        print(
            f"{column:24s} 불일치 {len(r['mismatch'])} "
            f"최대 차이 {r['max_diff']:.3g} {r['mismatch'][:5] or ''}"
        )
    flagged = {
        k: {f"{m}:{checked[f'{m}_reason_code']}" for m in METRICS}
        for k, (_, checked) in done.items()
        if any(checked[f"{m}_status"] != OK for m in METRICS)
    }
    print(f"새 문서 검사에서 판정 불가가 있는 추출 결과 {len(flagged)}개")
    for key, reasons in flagged.items():
        print(f"  {key} {', '.join(sorted(reasons))}")
    return 1 if any(r["mismatch"] for r in report.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
