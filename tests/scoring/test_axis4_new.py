"""새 문서 축 4 채점(이슈 #140 완료 조건 3: 항목별 판정·근거·절 출력, 10항목 판정 시에만 위치)."""

import argparse
import os
from pathlib import Path

import pytest

from signal_pipeline.scoring import axis4_new as N
from signal_pipeline.scoring import axis4_reference
from signal_pipeline.scoring.axis4_rules import ITEMS, MET, UNMET, Judgment

RAW_ROOT = os.environ.get("RAW_ROOT")
KEYWORD_ITEMS = ("나1", "3.1", "3.2", "3.3", "3.4", "4.3", "11.2")


@pytest.fixture(scope="module")
def ref():
    return axis4_reference.load()


def _row(seq, part, no, kind, text, title=None):
    return {
        "section_id": seq,
        "section_seq": seq,
        "part_seq": part,
        "source_section_no": no,
        "section_kind": kind,
        "section_title": title,
        "char_start": 0,
        "char_end": len(text),
        "extract_status": "OK",
        "section_text": text,
    }


def test_scoring_view_blanks_like_text_cond():
    rows = [
        _row(1, None, None, "other", "표지"),
        _row(2, 2, "10", "body", "위험"),
        _row(3, 2, "11", "body", "환매"),
        _row(4, 1, "1", "body", "요약"),
        _row(5, 5, "2", "body", "기타"),
    ]
    doc = N.scoring_view(rows, {}, etf_confirmed=False, etf_by_name=False)
    assert [s.section_text for s in doc.sections] == [
        "표지",
        "위험",
        None,
        None,
        "기타",
    ]


def test_not_extracted_gives_ten_undetermined_and_no_placement(ref):
    out = N.score(
        [],
        etf={"value": False},
        grade={"value": 2},
        corp_code=None,
        llm={},
        llm_ran=True,
        ref=ref,
    )
    assert out["part_a"]["counts"]["UNDETERMINED"] == len(ITEMS)
    assert (out["placement"], out["placement_reason"]) == (None, "NOT_EXTRACTED")
    assert out["part_a"]["sections"][0]["section"] == N.NO_SECTION
    assert out["part_b"]["status"] == "UNSUPPORTED"


def _judgments(statuses):
    return [
        Judgment(i, s, None if s in (MET, UNMET) else "X", checked_section_ids=(1,))
        for i, s in zip(ITEMS, statuses)
    ]


def _place(statuses, ref, llm_ran=True, llm_stopped=False):
    return N.placement_for(
        _judgments(statuses),
        llm_ran=llm_ran,
        llm_stopped=llm_stopped,
        grade=2,
        etf=False,
        corp_code=None,
        ref=ref,
    )


def test_keyword_only_has_no_placement(ref):
    assert _place([MET] * 10, ref, llm_ran=False) == (None, "LLM_NOT_RUN")


def test_budget_stop_is_not_reported_as_not_run(ref):
    got = _place([MET] * 10, ref, llm_ran=False, llm_stopped=True)
    assert got == (None, "LLM_BUDGET_STOPPED")


def test_all_judged_has_placement(ref):
    place, reason = _place([MET] * 9 + [UNMET], ref)
    assert reason is None
    assert place["none_ratio"] == {"unmet": 1, "judged": 10, "value": 0.1}
    assert place["residual"]["model_b"] is None


def test_undetermined_blocks_placement(ref):
    assert _place([MET] * 9 + ["UNDETERMINED"], ref) == (
        None,
        "UNDETERMINED_ITEMS:11.2",
    )


def test_zero_denominator(ref):
    assert _place(["NOT_APPLICABLE"] * 10, ref) == (None, "ZERO_DENOMINATOR")


def test_etf_estimate_sources():
    rows = [_row(1, None, None, "other", "OO증권상장지수투자신탁 투자설명서")]
    assert N.estimate_etf("yes", None, rows) == {"value": True, "source": "ARG"}
    assert N.estimate_etf("auto", "OO증권투자신탁", rows) == {
        "value": False,
        "source": "REPORT_NAME",
    }
    assert N.estimate_etf("auto", None, rows) == {
        "value": True,
        "source": "PDF_ESTIMATE",
    }


def test_non_pdf_input_is_not_extracted(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    record, rows = N.parse_pdf(bad, tmp_path / "work")
    assert record["extract_status"] == "EXTRACT_UNSUPPORTED_FORMAT"
    assert rows == []


def test_out_inside_raw_root_refused(tmp_path):
    assert N._inside(tmp_path / "a" / "b.json", str(tmp_path))
    assert not N._inside(tmp_path / "b.json", str(tmp_path / "a"))
    assert not N._inside(tmp_path / "b.json", None)


@pytest.mark.parametrize("option", ["--out", "--save-raw"])
def test_existing_output_refused_before_scoring(tmp_path, monkeypatch, option):
    """결과 파일이나 응답 원문 폴더에 이전 실행 결과가 있으면 채점(유료 호출) 전에 끝낸다."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    old = tmp_path / "raw/fee_structure/attempt-1.json"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    target = old if option == "--out" else tmp_path / "raw"
    called = []
    monkeypatch.setattr(N, "score_pdf", lambda *a, **k: called.append(a))
    monkeypatch.delenv("RAW_ROOT", raising=False)
    argv = ["axis4_new", str(pdf), "--with-llm", "--budget-usd", "0.1"]
    monkeypatch.setattr("sys.argv", [*argv, option, str(target)])

    assert N.main() == 2
    assert called == []
    assert old.read_bytes() == b"old"


@pytest.mark.parametrize(
    ("out", "raw"),
    [
        ("a.pdf/sub/o.json", None),  # 상위 경로가 일반 파일
        (None, "a.pdf/sub"),
        ("x", "x/raw"),  # 원문 저장이 결과 파일 자리에 폴더를 만든다
        ("x", "x"),
    ],
)
def test_unwritable_output_refused_before_scoring(tmp_path, monkeypatch, out, raw):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    called = []
    monkeypatch.setattr(N, "score_pdf", lambda *a, **k: called.append(a))
    monkeypatch.delenv("RAW_ROOT", raising=False)
    argv = ["axis4_new", str(pdf), "--with-llm", "--budget-usd", "0.1"]
    for option, value in (("--out", out), ("--save-raw", raw)):
        argv += [option, str(tmp_path / value)] if value else []
    monkeypatch.setattr("sys.argv", argv)

    assert N.main() == 2
    assert called == []


def test_output_beside_raw_dir_allowed(tmp_path):
    N.axis4_llm.check_out_path(tmp_path / "r/o.json", tmp_path / "r/raw")


@pytest.mark.skipif(
    not RAW_ROOT
    or not (Path(RAW_ROOT) / "raw/dart/20260901000010/body_pdf__v1.pdf").exists(),
    reason="RAW_ROOT 없음(로컬 signal-data 필요)",
)
def test_official_pdf_keyword_items_match():
    pdf = Path(RAW_ROOT) / "raw/dart/20260901000010/body_pdf__v1.pdf"
    args = argparse.Namespace(
        etf="auto", report_name=None, risk_grade=None, corp_code="00453804"
    )
    out = N.score_pdf(pdf, args)
    items = {
        j["item"]: j["status"]
        for g in out["part_a"]["sections"]
        for j in g["judgments"]
    }
    assert {i: items[i] for i in KEYWORD_ITEMS} == dict.fromkeys(KEYWORD_ITEMS, MET)
    assert out["estimates"]["risk_grade"]["value"] == 1
    assert out["placement_reason"] == "LLM_NOT_RUN"
