"""축 4 고정 입력 재현(이슈 #140 완료 조건 2: 5,040칸 100% 일치)."""

import json
import os
from pathlib import Path

import pytest

from signal_pipeline.scoring import axis4_llm, axis4_new
from signal_pipeline.scoring import axis4_replay as RP
from signal_pipeline.scoring.axis4_rules import (
    ITEMS,
    MET,
    DocInput,
    Judgment,
    LlmRow,
    SectionRow,
)

RAW_ROOT = os.environ.get("RAW_ROOT")


def test_doc_input_roundtrip():
    di = DocInput(
        document_id=7,
        sections=(SectionRow(1, 1, None, None, "other", "표지", 0, 10, "OK", "본문"),),
        llm={"key_risk_phrases": LlmRow(3, "FOUND", {"phrases": ["원금 손실"]})},
        etf_confirmed=False,
        etf_by_name=True,
    )
    data = json.loads(json.dumps(RP._doc_json(di), ensure_ascii=False))
    assert RP.doc_input(7, data) == di


def test_keywords_refused_when_sha_differs():
    with pytest.raises(ValueError, match="키워드 자산"):
        RP.keywords_for({"keyword_asset": {"sha256": "0" * 64}})


def test_snapshot_written_once(tmp_path):
    path = tmp_path / "s.jsonl.gz"
    lines = [{"snapshot_version": RP.SNAPSHOT_VERSION}, {"document_id": 1}]
    RP.write_snapshot(lines, path)
    assert RP.read_snapshot(path) == (lines[0], lines[1:])
    with pytest.raises(FileExistsError):
        RP.write_snapshot(lines, path)


@pytest.mark.skipif(
    not RAW_ROOT or not RP.snapshot_path(Path(RAW_ROOT), RP.SCORE_RUN).exists(),
    reason="RAW_ROOT 또는 스냅숏 없음(로컬 signal-data 필요)",
)
def test_replay_5040_and_csv_bytes():
    result = RP.replay(
        *RP.read_snapshot(RP.snapshot_path(Path(RAW_ROOT), RP.SCORE_RUN))
    )
    assert (result["docs"], result["slots"], result["equal"]) == (504, 5040, 5040)
    assert result["not_extracted_docs"] == 4
    assert result["csv_equal"]


def test_agreement_counts_and_cross_table():
    from signal_pipeline.scoring.axis4_replay import agreement

    out = agreement(
        [("나2", "MET", "MET"), ("나2", "UNMET", "MET"), ("4.1", "MET", "MET")]
    )
    assert out["나2"] == {"n": 2, "equal": 1, "cross": {"MET→MET": 1, "MET→UNMET": 1}}
    assert out["4.1"]["equal"] == 1


def test_fresh_continues_after_extraction_failure(tmp_path, monkeypatch):
    """둘째 PDF 추출이 실패해도 첫 문서 결과와 비용을 잃지 않고, 실패 사유를 불일치 기록에 남긴다."""
    docs = [
        {
            "rcept_no": rcept_no,
            "input": {"sections": [{}], "etf_by_name": False},
            "expected": [{"payload": {"item": i, "status": "MET"}} for i in ITEMS],
        }
        for rcept_no in ("1", "2")
    ]
    first, second = sorted(("1", "2"), key=lambda r: RP._sha(r.encode()))
    for rcept_no, body in ((first, b"readable"), (second, b"%PDF-1.4 broken")):
        pdf = tmp_path / "raw/dart" / rcept_no / "body_pdf__v1.pdf"
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(body)
    cover = {
        "section_id": 1,
        "section_seq": 1,
        "part_seq": None,
        "source_section_no": None,
        "section_kind": "other",
        "section_title": "표지",
        "char_start": 0,
        "char_end": 2,
        "extract_status": "OK",
        "section_text": "표지",
    }
    parse_pdf = axis4_new.parse_pdf

    def parse(pdf, work):
        if pdf.read_bytes() == b"readable":
            return {"extract_status": "EXTRACT_OK"}, [cover]
        return parse_pdf(pdf, work)

    usage = {
        "cost_usd": 0.01,
        "calls": 4,
        "input_tokens": 1,
        "output_tokens": 1,
        "stop_reason": None,
        "model": "m",
        "route": "r",
    }
    monkeypatch.setattr(axis4_new, "parse_pdf", parse)
    monkeypatch.setattr(
        axis4_new,
        "_run_llm",
        lambda *a, **k: ({}, {"enabled": True, "stop_reason": None, "fields": {}}),
    )
    monkeypatch.setattr(axis4_llm, "make_context", lambda *a, **k: None)
    monkeypatch.setattr(axis4_llm, "report", lambda ctx, summary: usage)
    header = {"keyword_asset": {"sha256": axis4_new.OFFICIAL_KEYWORD_SHA}}

    out = RP.fresh(header, docs, tmp_path, sample=2, budget_usd=0.1)

    assert out["docs"] == [first, second]
    assert out["cost_usd"] == 0.01
    failed = [m for m in out["mismatches"] if m["rcept_no"] == second]
    assert len(failed) == len(ITEMS)
    assert all(m["llm_fields"] == {} for m in failed)
    assert all(m["extraction"]["status"] != "EXTRACT_OK" for m in failed)
    assert all(m["extraction"]["reason"] for m in failed)


def _refuse_paid_calls(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("유료 호출 준비까지 진행됨")

    monkeypatch.setattr(axis4_llm, "make_context", fail)
    return {"keyword_asset": {"sha256": axis4_new.OFFICIAL_KEYWORD_SHA}}


@pytest.mark.parametrize("sample", [0, -1])
def test_fresh_refuses_non_positive_sample(tmp_path, monkeypatch, sample):
    header = _refuse_paid_calls(monkeypatch)
    with pytest.raises(ValueError, match="--sample"):
        RP.fresh(header, [], tmp_path, sample=sample, budget_usd=0.1)


def test_fresh_refuses_used_raw_dir(tmp_path, monkeypatch):
    header = _refuse_paid_calls(monkeypatch)
    raw = tmp_path / "raw-out"
    (raw / "2026").mkdir(parents=True)
    with pytest.raises(ValueError, match="--save-raw"):
        RP.fresh(header, [], tmp_path, sample=1, budget_usd=0.1, save_raw=raw)


def test_raw_dir_new_or_empty_allowed(tmp_path):
    axis4_llm.check_raw_dir(None)
    axis4_llm.check_raw_dir(tmp_path / "new")
    axis4_llm.check_raw_dir(tmp_path)
    file = tmp_path / "file"
    file.write_bytes(b"")
    with pytest.raises(ValueError, match="--save-raw"):
        axis4_llm.check_raw_dir(file)


def _replay_doc(items):
    empty = DocInput(1, (), {}, etf_confirmed=False, etf_by_name=False)
    return {
        "document_id": 1,
        "rcept_no": "20260901000001",
        "input": json.loads(json.dumps(RP._doc_json(empty))),
        "expected": [{"payload": {"item": i}, "reason_code": None} for i in items],
        "export_sections": [],
    }


REPLAY_HEADER = {
    "keyword_asset": {"sha256": axis4_new.OFFICIAL_KEYWORD_SHA},
    "official_csv_sha256": "0" * 64,
}


@pytest.mark.parametrize("items", [ITEMS[:-1], (*ITEMS, "x"), ITEMS[::-1]])
def test_replay_refuses_wrong_expected_items(items):
    with pytest.raises(ValueError, match="10항목"):
        RP.replay(REPLAY_HEADER, [_replay_doc(items)])


def test_replay_reports_section_missing_from_snapshot(monkeypatch):
    """새 판정의 근거 절이 스냅숏에 없어도 멈추지 않고 불일치 요약을 낸다."""
    evidence = ({"section_id": 9, "char_start": 0, "char_end": 1},)
    monkeypatch.setattr(
        RP,
        "judge_document",
        lambda *a: [Judgment(item=i, status=MET, evidence=evidence) for i in ITEMS],
    )
    result = RP.replay(REPLAY_HEADER, [_replay_doc(ITEMS)])
    assert result["equal"] == 0
    assert not result["csv_equal"]
    assert "20260901000001" in result["csv_error"]
