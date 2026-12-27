"""축 1·2 원지표 계산 테스트. 단어목록은 직접 만든 가짜이고 700선 원본과 signal-data를 쓰지 않는다."""

import hashlib
import json
from pathlib import Path

import pytest

from signal_pipeline.scoring import axis12
from signal_pipeline.scoring.axis12 import (
    HEADINGS_NOT_FOUND,
    OK,
    SOURCE_SECTION_MISSING,
    TABLE_SPLIT_FAILED,
    UNDETERMINED,
    ZERO_DENOMINATOR,
    body_texts,
    check_new_document,
    compute,
    fix_spaced_runs,
    glossary_entries,
    load_analyzer,
    merge_suffixes,
    split_sentences,
    split_units,
    tokenize_lines,
    uncovered_part_ratio,
    unexplained,
)

TERMS_CSV = """번호,용어(붙임),분류
1,기린목장,복합어
2,환매,한 단어
3,수익률,명사+접미사
4,XYZ,영문·약어
"""
KIWI_DICT = "기린목장\tNNG\t0\n"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    root = tmp_path_factory.mktemp("terms")
    terms, words = root / "terms.csv", root / "words.txt"
    terms.write_text(TERMS_CSV, encoding="utf-8-sig")
    words.write_text(KIWI_DICT, encoding="utf-8")
    return terms, words


@pytest.fixture(scope="module")
def an(files):
    return load_analyzer(*files, *map(_digest, files))


def span(text: str, part: str) -> dict:
    start = text.index(part)
    return {"char_start": start, "char_end": start + len(part)}


def section(text: str, title: str, body: str) -> dict:
    title_span = span(text, title)
    return {
        "section_kind": "body",
        "title_char_start": title_span["char_start"],
        "title_char_end": title_span["char_end"],
        "char_start": title_span["char_start"],
        "char_end": span(text, body)["char_end"],
    }


def make_structure(text: str, sections=(), blocks=(), parts=None, **extra) -> dict:
    whole = [
        {"part_seq": 1, "char_start": 0, "char_end": len(text)},
        {"part_seq": 2, "char_start": len(text), "char_end": len(text)},
    ]
    return {
        "table_split_status": "OK",
        "page_starts": [0],
        "parts": whole if parts is None else parts,
        "sections": list(sections),
        "blocks": list(blocks),
        **extra,
    }


def test_sha256_mismatch_stops(files):
    with pytest.raises(ValueError, match="sha256 불일치"):
        load_analyzer(*files)  # 기본 기대값은 700선 원본


def test_tables_and_titles_removed_by_metric():
    title, before = "1. 제목", "표 앞 문장이다."
    numbers, words = "10 20 30", "표 안 문장이다."
    text = f"{title}\n{before}\n{numbers}\n{words}\n끝 문장이다."
    structure = make_structure(
        text,
        [section(text, title, "끝 문장이다.")],
        [
            {"kind": "table", "has_sentences": False, **span(text, numbers)},
            {"kind": "table", "has_sentences": True, **span(text, words)},
        ],
    )
    got = body_texts(text, structure)
    assert got.asl.split("\n") == ["", "", before, "", "", words, "끝 문장이다.", ""]
    assert numbers not in got.asl_comparison and words not in got.asl_comparison
    assert title not in got.asl_comparison
    assert got.term == text + "\n"


def test_missed_page_number_only_at_page_end():
    page1 = "본문이다.\n12\n이어진다.\n- 1 -\n"
    page2 = "머리글\n둘째 쪽이다.\n2\n꼬리글\n"
    page3 = "셋째 쪽이다.\n7\n3\n"
    text = page1 + page2 + page3
    furniture = [
        {"kind": "page_furniture", **span(text, t)} for t in ("머리글", "꼬리글", "3\n")
    ]
    structure = make_structure(
        text,
        blocks=furniture,
        page_starts=[0, len(page1), len(page1 + page2)],
    )
    lines = [x for x in body_texts(text, structure).term.split("\n") if x]
    # 문장 사이의 12는 남고, 쪽 번호가 이미 표시된 셋째 쪽의 7은 건드리지 않는다
    assert lines == [
        "본문이다.",
        "12",
        "이어진다.",
        "둘째 쪽이다.",
        "셋째 쪽이다.",
        "7",
    ]


def test_sections_without_position_are_skipped():
    text = "1. 제목\n본문이다."
    lost = {
        "section_kind": "body",
        "char_start": None,
        "char_end": None,
        "title_char_start": None,
        "title_char_end": None,
    }
    summary = {**section(text, "1. 제목", "본문이다."), "section_kind": "summary"}
    got = body_texts(text, make_structure(text, [lost, summary]))
    assert got.source == "parts"  # 위치가 있는 본문 절이 없으면 부 범위를 쓴다


def test_spaced_run_needs_three_letters(an):
    assert fix_spaced_runs(an.kiwi, "보 수 를 지 급") == "보수를 지급"
    assert fix_spaced_runs(an.kiwi, "채 권 매매") == "채 권 매매"


def test_split_units_rules():
    text = "첫 줄은\n이어진다.\n새 문장\n\n빈 줄 뒤\n가. 목록\n- 기호 1. 중간 기호"
    assert split_units(text) == [
        "첫 줄은 이어진다.",
        "새 문장",
        "빈 줄 뒤",
        "가. 목록",
        "- 기호",
        "1. 중간 기호",
    ]


def test_period_after_number_is_not_sentence_end(an):
    text = "보수는 연 1.5%이고 2026.03.27 기준이다. 다음 문장이다."
    assert split_sentences(an.kiwi, text) == [
        "보수는 연 1.5%이고 2026.03.27 기준이다.",
        "다음 문장이다.",
    ]


def test_suffix_merged_into_noun(an):
    tokens = merge_suffixes(an.kiwi.tokenize("수익률"))
    assert [(form, tag) for form, tag, *_ in tokens] == [("수익률", "NNG")]


def test_english_term_counted_only_as_occurrence(an):
    text = "XYZ 환매 XYZ"
    got = axis12.term_density(an, text, tokenize_lines(an.kiwi, text))
    assert (got["term_types"], got["noun_types"]) == (1, 1)
    assert got["english_term_count"] == 2

    for words, density in ((999, None), (1000, 1.0)):
        text = "환매 " * words
        got = axis12.term_density(an, text, tokenize_lines(an.kiwi, text))
        assert got["term_density_1000"] == density


def test_fixed_length_density_drops_short_tail(an):
    text = "환매 투자\n투자 환매\n환매"
    tokens = tokenize_lines(an.kiwi, text)
    assert axis12.fixed_length_density(text, tokens, an.terms, 2) == 0.5


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("환매란 돈을 돌려받는 것이다.", []),
        ("환매는 돈을 돌려받는 것을 말한다.", []),
        ("환매를 신청한다.\n환매란 돈을 돌려받는 것이다.", []),
        (
            "환매를 신청한다.\n서류를 낸다.\n환매란 돈을 돌려받는 것이다.",
            ["환매"],
        ),
        ("환매를 신청한다.\n서류를 낸다.\n[붙임 1] 용어풀이\n환매  돌려받는 것", []),
        ("환매는 기린목장이 붙는 것을 말한다.", ["기린목장"]),
    ],
    ids=["OO란", "말한다", "다음 문장", "두 문장 뒤", "용어 목록", "주어 첫 단어만"],
)
def test_unexplained_terms(an, text, missing):
    hard = axis12.noun_types(tokenize_lines(an.kiwi, text)) & an.terms
    got = unexplained(an, text, hard)
    assert got["unexplained_terms"] == missing
    assert got["unexplained_types"] == len(missing)
    assert got["has_glossary"] == ("용어풀이" in text)


def test_glossary_uses_last_heading():
    text = "용어풀이\n가나  앞\n[참고] 펀드용어의 정리\n환매(중도)  뜻\n펀드란"
    assert glossary_entries(text) == {"환매", "펀드"}
    assert glossary_entries("용어풀이는 뒤에 있다") is None


def test_parts_only_document(an):
    text = "표지\n제1부 모집\n서류를 낸다.\n제2부 펀드\n환매는 투자자가 신청한다."
    first, second = text.index("제1부"), text.index("제2부")
    parts = [
        {"part_seq": 1, "char_start": first, "char_end": second},
        {"part_seq": 2, "char_start": second, "char_end": len(text)},
    ]
    structure = make_structure(text, parts=parts)
    got = compute(text, structure, an)
    assert (got["body_source"], got["note"]) == ("parts", axis12.PARTS_NOTE)
    assert set(got) == set(axis12.RESULT_KEYS)
    assert got["unexplained_terms"] == ["환매"]
    assert got["axis2_raw"] == (got["term_density"] + 1) / 2
    assert "표지" not in body_texts(text, structure).term
    assert check_new_document(got, structure) == got


def test_no_body_is_undetermined(an):
    structure = make_structure("간이", parts=[])
    got = compute("간이", structure, an)
    for result in (got, check_new_document(got, structure)):
        assert result["asl"] is None
        assert {result[f"{m}_status"] for m in axis12.METRICS} == {UNDETERMINED}
        assert {result[f"{m}_reason_code"] for m in axis12.METRICS} == {
            HEADINGS_NOT_FOUND
        }


def test_table_split_failure_only_affects_asl(an):
    text = "환매를 신청한다."
    structure = make_structure(text, table_split_status="FAILED")
    got = check_new_document(compute(text, structure, an), structure)
    assert (got["asl_status"], got["asl_reason_code"]) == (
        UNDETERMINED,
        TABLE_SPLIT_FAILED,
    )
    assert got["asl"] is None and got["axis2_status"] == OK


def test_new_document_zero_counts(an):
    no_terms = "서류를 낸다."
    structure = make_structure(no_terms)
    got = check_new_document(compute(no_terms, structure, an), structure)
    assert (got["asl_status"], got["term_density_status"]) == (OK, OK)
    assert got["term_density"] == 0
    assert got["unexplained_reason_code"] == ZERO_DENOMINATOR
    assert got["axis2_reason_code"] == ZERO_DENOMINATOR

    structure = make_structure("\n")
    before = compute("\n", structure, an)
    after = check_new_document(before, structure)
    assert before["asl_status"] == OK  # v0 규칙은 그대로 둔다
    assert {after[f"{m}_reason_code"] for m in axis12.METRICS} == {ZERO_DENOMINATOR}


def test_new_document_missing_body(an):
    title, body = "1. 제목", "환매를 신청한다."
    text = f"{title}\n{body}"
    kept = [section(text, title, body)]
    full = make_structure(text, kept)
    assert uncovered_part_ratio(full) == 0

    longer = text + "가" * len(text)
    lost = make_structure(longer, kept)
    assert uncovered_part_ratio(lost) == 0.5
    before = compute(longer, lost, an)
    after = check_new_document(before, lost)
    assert before["asl_status"] == before["axis2_status"] == OK
    assert {after[f"{m}_reason_code"] for m in axis12.METRICS} == {
        SOURCE_SECTION_MISSING
    }
    assert after["axis2_raw"] is None and after["sentences"] == before["sentences"]

    for used, reason in ((90, None), (89, SOURCE_SECTION_MISSING)):  # 10%, 11%
        padded = "가" * 100
        near = make_structure(padded, [{**kept[0], "char_start": 0, "char_end": used}])
        checked = check_new_document(before, near)
        assert checked["asl_reason_code"] == reason

    # 제1부나 제2부 표제를 못 읽으면 누락 비율은 0이어도 판정 불가
    for found in (1, 2):
        one_part = make_structure(
            text, kept, parts=[{**full["parts"][0], "part_seq": found}]
        )
        assert uncovered_part_ratio(one_part) == 0
        after = check_new_document(before, one_part)
        assert after["asl_reason_code"] == SOURCE_SECTION_MISSING

    no_parts = make_structure(text, kept, parts=[])
    after = check_new_document(compute(text, no_parts, an), no_parts)
    assert after["asl_reason_code"] == HEADINGS_NOT_FOUND


def test_compare_reports_mismatch():
    v0 = {
        "1": {
            "접수번호": "1",
            "asl": "2.0",
            "sentences": "3.0",
            "unexplained_terms": "",
        }
    }
    same = {"1": {"asl": 2.0 + 1e-10, "sentences": 3, "unexplained_terms": []}}
    assert not any(r["mismatch"] for r in axis12.compare(v0, same).values())
    other = {"1": {"asl": 2.1, "sentences": None, "unexplained_terms": ["환매"]}}
    assert all(r["mismatch"] == ["1"] for r in axis12.compare(v0, other).values())
    nan = {"1": {**same["1"], "asl": float("nan")}}
    assert axis12.compare(v0, nan)["asl"]["mismatch"] == ["1"]
    with pytest.raises(ValueError, match="계산하지 않는 v0 칼럼"):
        axis12.compare({"1": {"모르는칼럼": ""}}, same)


def _extracted(root: Path, sha: str, key: str) -> Path:
    folder = root / "derived" / sha / axis12.PARSER_VERSION
    folder.mkdir(parents=True)
    body = json.dumps({"source_key": key})
    (folder / "structure.json").write_text(body, encoding="utf-8")
    return folder


def test_duplicate_folders_refused(tmp_path):
    first = _extracted(tmp_path, "a", "1")
    assert axis12.find_folders(tmp_path) == {"1": first}
    _extracted(tmp_path, "b", "1")
    with pytest.raises(ValueError, match="둘 이상"):
        axis12.find_folders(tmp_path)


def _run_main(monkeypatch, root, files, *extra):
    argv = ["axis12", str(root), "--terms", str(files[0]), "--kiwi-dict", str(files[1])]
    monkeypatch.setattr("sys.argv", [*argv, *extra])
    return axis12.main()


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_limit_must_be_positive(tmp_path, monkeypatch, files, limit):
    with pytest.raises(SystemExit) as error:
        _run_main(monkeypatch, tmp_path, files, "--limit", limit)
    assert error.value.code == 2


def test_unreadable_document_is_input_error(tmp_path, monkeypatch, files, capsys):
    """text.txt가 없으면 대조 불일치(1)가 아니라 입력 오류(2)로 끝난다."""
    _extracted(tmp_path, "a", "1")
    monkeypatch.setattr(axis12, "check_sha256", lambda *a: None)
    monkeypatch.setattr(axis12, "read_axis12", lambda path: {"1": {}})
    monkeypatch.setattr(axis12, "_init_worker", _no_analyzer)
    assert _run_main(monkeypatch, tmp_path, files, "--workers", "1") == 2
    assert "text.txt" in capsys.readouterr().err


def _no_analyzer(terms: Path, kiwi_dict: Path) -> None:
    """작업 프로세스에서 700선 원본 없이 시작하게 한다."""
