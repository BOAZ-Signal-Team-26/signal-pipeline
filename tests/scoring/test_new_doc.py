"""PDF 1건의 두 채점 연결(이슈 #145). PDF 추출과 LLM 응답은 가짜로 바꾼다."""

import argparse
import json
import sys
from pathlib import Path

import httpx
import pytest

from signal_pipeline.extraction.bedrock import MODELS, TOKEN_ENV, BedrockClient
from signal_pipeline.scoring import axis4_new, axis4_store, new_doc
from signal_pipeline.scoring.axis4_rules import UNDETERMINED, UNMET

NOT_FOUND = {
    "status": "NOT_FOUND",
    "value": None,
    "evidence": [],
    "reason_code": "NOT_IN_DOCUMENT",
    "notes": None,
}


def _row(seq, part, no, kind, text, status="EXTRACT_OK"):
    return {
        "section_id": seq, "section_seq": seq, "part_seq": part,
        "source_section_no": no, "section_kind": kind, "section_title": None,
        "char_start": None if text is None else 0,
        "char_end": None if text is None else len(text),
        "extract_status": status, "section_text": text,
    }  # fmt: skip


def _rows(risk="위험에 관한 다른 글"):
    status = "EXTRACT_OK" if risk is not None else "SECTION_NOT_LOCATED"
    return [
        _row(1, None, None, "other", "표지 본문"),
        _row(2, 2, "10", "body", risk, status),
        _row(3, 2, "11", "body", "환매 본문"),
        _row(4, 2, "13", "body", "보수 본문"),
    ]


def _args(**kw):
    return argparse.Namespace(
        **{
            "etf": "no", "report_name": None, "risk_grade": 2, "corp_code": None,
            "with_llm": False, "budget_usd": None, "save_raw": None,
            "terms": None, "kiwi_dict": None,
        }
        | kw
    )  # fmt: skip


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    """추출을 _rows()로 바꾼 PDF. 수수료 표는 읽지 못한 것으로 둔다."""
    record = {"extract_status": "EXTRACT_OK", "structure_manifest_path": "x/s.json"}
    monkeypatch.setattr(axis4_new, "parse_pdf", lambda pdf, work: (record, _rows()))
    monkeypatch.setattr(axis4_new.axis4_llm, "fee_table_for", lambda *a: None)
    path = tmp_path / "a.pdf"
    path.write_bytes(b"%PDF-")
    return path


def _client(monkeypatch, status=200, envelope=NOT_FOUND):
    monkeypatch.setenv(TOKEN_ENV, "fake-token")
    body = {
        "output": {"message": {"content": [{"text": json.dumps(envelope)}]}},
        "usage": {"inputTokens": 100, "outputTokens": 50},
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json=body))
    return BedrockClient(MODELS["lite"], max_retries=0, transport=transport)


def _item(result, item):
    return next(
        (group, j)
        for group in result["disclosure"]["sections"]
        for j in group["judgments"]
        if j["item"] == item
    )


def test_item_sections_match_dashboard(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "dashboard"))
    from constants import AXIS4_ITEMS

    assert axis4_store.ITEM_SECTIONS == {
        i["item"]: i["source_section"] for i in AXIS4_ITEMS
    }


def test_unread_section_is_not_counted_as_absent(pdf, monkeypatch):
    """같은 항목: 절을 읽었는데 설명이 없으면 없음, 절을 못 읽었으면 판정 불가."""
    group, judgment = _item(new_doc.score_document(pdf, _args()), "3.1")
    assert judgment["status"] == UNMET
    assert (group["counts"][UNMET], group["counts"][UNDETERMINED]) == (3, 0)

    record = {"extract_status": "EXTRACT_OK", "structure_manifest_path": "x/s.json"}
    monkeypatch.setattr(axis4_new, "parse_pdf", lambda *a: (record, _rows(None)))
    group, judgment = _item(new_doc.score_document(pdf, _args()), "3.1")
    assert judgment["status"] == UNDETERMINED
    assert (group["counts"][UNMET], group["counts"][UNDETERMINED]) == (0, 3)


def test_other_dictionary_gives_no_term_value_or_position(pdf, tmp_path):
    terms, words = tmp_path / "t.csv", tmp_path / "k.txt"
    terms.write_text("번호,용어(붙임),분류\n1,환매,한 단어\n", encoding="utf-8")
    words.write_text("환매\tNNG\t0\n", encoding="utf-8")
    got = new_doc.score_document(pdf, _args(terms=terms, kiwi_dict=words))
    assert got["reading"]["state"] == new_doc.FAILED
    for name in ("term_density", "unexplained"):
        metric = got["reading"]["metrics"][name]
        assert metric["status"] == UNDETERMINED
        assert metric["reason_code"] == "TERMS_MISMATCH"
        assert (metric["value"], metric["position"]) == (None, None)
    assert got["disclosure"]["state"] == new_doc.COMPLETED


def test_without_dictionary_only_reading_is_skipped(pdf):
    got = new_doc.score_document(pdf, _args())
    assert got["reading"]["state"] == new_doc.NOT_RUN
    assert got["reading"]["reason_code"] == "TERMS_NOT_PROVIDED"
    assert got["disclosure"]["state"] == new_doc.COMPLETED
    assert got["llm"]["state"] == "NOT_REQUESTED"
    assert not new_doc.finished(got)


def test_steps_once_in_order_even_when_everything_fails(pdf, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("디스크 오류")

    monkeypatch.setattr(axis4_new, "parse_pdf", broken)
    monkeypatch.setattr(axis4_new, "score_extracted", broken)
    seen = []
    got = new_doc.score_document(pdf, _args(), on_step=seen.append)
    assert seen == list(new_doc.STEPS)
    assert got["extraction"]["status"] == "EXTRACT_ERROR"
    assert got["disclosure"]["state"] == new_doc.FAILED
    assert got["reading"]["reason_code"] == new_doc.NOT_EXTRACTED
    json.dumps(got)


@pytest.mark.parametrize(
    ("budget", "status", "envelope", "state"),
    [
        (1.0, 200, NOT_FOUND, "COMPLETED"),
        (0.001, 200, NOT_FOUND, "BUDGET_STOPPED"),
        (1.0, 500, NOT_FOUND, "CALL_FAILED"),
        (1.0, 200, {"status": "?"}, "PARTIAL"),
    ],
)
def test_llm_states(pdf, monkeypatch, budget, status, envelope, state):
    client = _client(monkeypatch, status, envelope)
    got = new_doc.score_document(
        pdf, _args(with_llm=True, budget_usd=budget), client=client
    )
    assert got["llm"]["state"] == state
    assert _item(got, "3.1")[1]["status"] == UNMET
    if state != "COMPLETED":  # 부르지 못한 항목을 없음으로 세지 않는다
        assert _item(got, "4.1")[1]["status"] == UNDETERMINED
    if state == "BUDGET_STOPPED":
        assert got["disclosure"]["placement_reason"] == "LLM_BUDGET_STOPPED"


def test_missing_key_keeps_keyword_items(pdf, monkeypatch):
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    got = new_doc.score_document(pdf, _args(with_llm=True, budget_usd=0.1))
    assert (got["llm"]["state"], got["llm"]["error"]) == ("CALL_FAILED", "RuntimeError")
    assert _item(got, "3.1")[1]["status"] == UNMET
    assert got["disclosure"]["placement"] is None


def test_llm_call_is_limited_to_60_seconds(pdf, monkeypatch):
    seen = {}

    def fake(model, **kwargs):
        seen.update(kwargs)
        raise RuntimeError("여기까지만 확인")

    monkeypatch.setattr(new_doc, "BedrockClient", fake)
    new_doc.score_document(pdf, _args(with_llm=True, budget_usd=0.1))
    assert seen == {"timeout": 60.0, "max_retries": 0}


def test_dictionary_files_must_come_together(pdf, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["new_doc", str(pdf), "--terms", "t.csv"])
    assert new_doc.main() == 2
    assert "함께 지정" in capsys.readouterr().err


def _broken(*args, **kwargs):
    raise KeyError("채점 코드 오류")


def test_scoring_error_keeps_llm_cost_and_is_not_a_call_failure(pdf, monkeypatch):
    client = _client(monkeypatch)
    monkeypatch.setattr(axis4_new, "estimate_grade", _broken)
    got = new_doc.score_document(
        pdf, _args(with_llm=True, budget_usd=1.0), client=client
    )
    assert got["disclosure"]["state"] == new_doc.FAILED
    assert got["disclosure"]["reason_code"] == "KeyError"
    assert got["llm"]["state"] == "COMPLETED"
    assert got["llm"]["cost_usd"] > 0


def test_unexpected_llm_error_counts_reserved_cost(pdf, monkeypatch):
    client = _client(monkeypatch)
    monkeypatch.setattr(client, "converse", _broken)
    got = new_doc.score_document(
        pdf, _args(with_llm=True, budget_usd=1.0), client=client
    )
    assert (got["llm"]["state"], got["llm"]["error"]) == ("CALL_FAILED", "KeyError")
    assert got["llm"]["cost_usd"] > 0
    assert _item(got, "3.1")[1]["status"] == UNMET


def test_unexpected_dictionary_error_keeps_disclosure(pdf, monkeypatch):
    monkeypatch.setattr(new_doc.axis12, "check_sha256", lambda *a: None)
    monkeypatch.setattr(new_doc.axis12, "load_analyzer", _broken)
    seen = []
    got = new_doc.score_document(
        pdf, _args(terms=pdf, kiwi_dict=pdf), on_step=seen.append
    )
    assert seen == list(new_doc.STEPS)
    assert (got["reading"]["state"], got["reading"]["reason_code"]) == (
        new_doc.FAILED,
        "KeyError",
    )
    assert got["disclosure"]["state"] == new_doc.COMPLETED
