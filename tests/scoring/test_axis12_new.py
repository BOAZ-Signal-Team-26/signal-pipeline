"""읽기 난이도의 기준 문서 비교와 고칠 위치(이슈 #145). 단어목록은 직접 만든 가짜를 쓴다."""

import copy
import hashlib

import pytest

from signal_pipeline.scoring import axis12
from signal_pipeline.scoring import axis12_new as N
from signal_pipeline.scoring import axis12_reference as R


@pytest.fixture(scope="module")
def ref():
    return R.load()


@pytest.fixture(scope="module")
def an(tmp_path_factory):
    root = tmp_path_factory.mktemp("terms")
    terms, words = root / "terms.csv", root / "words.txt"
    terms.write_text(
        "번호,용어(붙임),분류\n1,환매,한 단어\n2,수익률,한 단어\n", encoding="utf-8-sig"
    )
    words.write_text("환매\tNNG\t0\n", encoding="utf-8")
    shas = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (terms, words)]
    return axis12.load_analyzer(terms, words, *shas)


def test_reference_position_of_known_document(ref):
    assert ref.n == 485
    assert ref.meta["excluded"] == ["20260901000055"]
    got = R.position(ref.values["asl"], 14.627379873073435)
    assert got["above_pct"] == pytest.approx(49.6907, abs=1e-4)
    assert got["same"] == 1


def test_position_counts_near_equal_values_as_same():
    got = R.position([1.0, 2.0, 2.0, 3.0], 2.0 + 1e-12)
    assert got == {"above_pct": 25.0, "same": 2, "reference_n": 4}


def test_reference_from_other_dictionary_refused(ref):
    data = copy.deepcopy(ref.meta) | {"rows": [], "peers": {}}
    data["environment"]["terms_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="조건과 다름"):
        R.from_bundle(data)


def test_section_length_thresholds():
    assert N.section_length([10] * 9, [])["asl"] is None
    assert N.section_length([10] * 39, [9.0] * 30)["peer_median"] is None
    assert N.section_length([10] * 40, [9.0] * 29)["peer_median"] is None
    assert N.section_length([10] * 40, [9.0] * 30)["peer_median"] == 9
    assert N.section_length([100, 101], [])["long_sentences"] == 1


def test_section_key_uses_title_only_where_numbers_are_mixed():
    assert R.section_key(2, "8", "8. 집합투자기구의 투자대상") == "2|8"
    assert R.section_key(3, "4", "4. 집합투자 기구의 회계감사인(예시)") == (
        "3|집합투자기구의회계감사인"
    )


LONG = " ".join(["운용"] * 60 + ["환 매 청 구"] + ["자산"] * 60) + " 한다."


def _document():
    """긴 문장 앞에 쪽 번호가 있고 문장 중간에서 줄이 바뀌며, 용어가 한 글자씩 띄어져 있는 문서."""
    title = "1. 제목"
    half = len(LONG) // 4
    text = f"{title}\n짧은 문장이다.\n- 7 -\n{LONG[:half]}\n{LONG[half:]}\n끝 문장이다."
    page = text.index("- 7 -")
    section = {
        "section_seq": 5, "section_kind": "body", "part_seq": 2,
        "source_section_no": "8", "title": title,
        "title_char_start": 0, "title_char_end": len(title),
        "char_start": 0, "char_end": len(text),
    }  # fmt: skip
    structure = {
        "table_split_status": "OK",
        "page_starts": [0, page + 6],
        "parts": [
            {"part_seq": 1, "char_start": 0, "char_end": 0},
            {"part_seq": 2, "char_start": 0, "char_end": len(text)},
        ],
        "sections": [section],
        "blocks": [
            {"kind": "page_furniture", "char_start": page, "char_end": page + 5}
        ],
    }
    return text, structure


def _solid(s):
    return "".join(s.split())


def test_fix_locations_point_at_original_text(an, ref):
    text, structure = _document()
    got = N.read_document(text, structure, an, ref)
    (sentence,) = got["fix_locations"]["long_sentences"]
    assert (sentence["section_seq"], sentence["page"]) == (5, 2)
    assert sentence["words"] > N.LONG_SENTENCE
    original = text[sentence["char_start"] : sentence["char_end"]]
    assert _solid(original) == _solid(LONG)
    (term,) = got["fix_locations"]["unexplained_terms"]
    assert term["term"] == "환매"
    assert _solid(text[term["char_start"] : term["char_end"]]) == "환매"
    assert term["page"] == 2
    assert got["sections"][0]["unexplained_terms"] == ["환매"]
    assert got["sections"][0]["length"]["long_sentences"] == 1


def test_missing_body_gives_no_value_and_no_position(an, ref):
    text, structure = _document()
    structure["parts"][1]["char_end"] = len(text) * 5  # 본문 80%가 절에 들지 않음
    got = N.read_document(text, structure, an, ref)
    for metric in got["metrics"].values():
        assert (metric["status"], metric["value"], metric["position"]) == (
            axis12.UNDETERMINED,
            None,
            None,
        )
        assert metric["reason_code"] == axis12.SOURCE_SECTION_MISSING
    assert got["sections"] == []
