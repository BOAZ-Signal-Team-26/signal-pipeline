"""새 문서 LLM 4필드(이슈 #140). 가짜 Bedrock 응답만 쓴다(실제 호출 없음)."""

import json

import httpx
import pytest

from signal_pipeline.extraction.bedrock import MODELS, TOKEN_ENV, BedrockClient
from signal_pipeline.scoring import axis4_llm as L

NOT_FOUND = {
    "status": "NOT_FOUND",
    "value": None,
    "evidence": [],
    "reason_code": "NOT_IN_DOCUMENT",
    "notes": None,
}


def _row(seq, part, no, kind, text):
    return {
        "section_id": seq,
        "section_seq": seq,
        "part_seq": part,
        "source_section_no": no,
        "section_kind": kind,
        "section_title": None,
        "char_start": 0,
        "char_end": len(text),
        "extract_status": "EXTRACT_OK",
        "section_text": text,
    }


ROWS = [
    _row(1, None, None, "other", "표지 본문"),
    _row(2, None, None, "summary", "요약정보 본문"),
    _row(3, 2, "10", "body", "투자위험 본문"),
    _row(4, 2, "11", "body", "환매 본문"),
    _row(5, 2, "13", "body", "보수 본문"),
]


def _body(envelope, usage=True):
    data = {
        "output": {
            "message": {"content": [{"text": json.dumps(envelope, ensure_ascii=False)}]}
        }
    }
    if usage:
        data["usage"] = {"inputTokens": 100, "outputTokens": 50}
    return json.dumps(data).encode()


def _ctx(tmp_path, monkeypatch, handler, budget):
    monkeypatch.setenv(TOKEN_ENV, "fake-token")
    client = BedrockClient(
        MODELS["lite"], max_retries=0, transport=httpx.MockTransport(handler)
    )
    return L.make_context(tmp_path, budget, client)


def _fis(etf=False):
    return L.field_inputs(ROWS, etf=etf, fee=None, raw_sha="0" * 64, parser="p")


def test_etf_drops_redemption_terms():
    assert [f.field_name for f in _fis(etf=True)] == [
        "principal_loss_notice",
        "key_risk_phrases",
        "fee_structure",
    ]
    assert len(_fis()) == 4


@pytest.mark.parametrize("budget", [None, 0, -1, float("inf"), float("nan")])
def test_budget_must_be_finite_positive(budget):
    with pytest.raises(ValueError):
        L.check_budget(budget)


def test_budget_refuses_before_first_call(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=_body(NOT_FOUND))

    ctx = _ctx(tmp_path, monkeypatch, handler, budget=0.001)
    rows, summary = L.run_llm(ctx, _fis())
    assert seen == []
    assert rows == {}
    assert ctx.stop_reason
    assert all(s["attempts"] == 0 for s in summary.values())


def test_missing_usage_charged_at_estimate_stops_second_call(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=_body(NOT_FOUND, usage=False))

    ctx = _ctx(tmp_path, monkeypatch, handler, budget=0.015)
    rows, _ = L.run_llm(ctx, _fis())
    assert len(seen) == 1
    assert list(rows) == ["principal_loss_notice"]
    assert ctx.cost > 0.01
    assert ctx.stop_reason


def test_failed_then_retry_selects_last_ok(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(500, content=b"boom")
        return httpx.Response(200, content=_body(NOT_FOUND))

    ctx = _ctx(tmp_path, monkeypatch, handler, budget=1.0)
    rows, summary = L.run_llm(ctx, _fis())
    assert summary["principal_loss_notice"]["attempts"] == 2
    assert rows["principal_loss_notice"].value_json["status"] == "NOT_FOUND"
    assert [r.extraction_id for r in rows.values()] == [1, 2, 3, 4]
    assert len(calls) == 5
    assert ctx.stop_reason is None


def test_no_source_section_skips_call(tmp_path, monkeypatch):
    def handler(request):
        raise AssertionError("호출하면 안 됨")

    ctx = _ctx(tmp_path, monkeypatch, handler, budget=1.0)
    fis = L.field_inputs(ROWS[:1], etf=True, fee=None, raw_sha="0" * 64, parser="p")
    rows, _ = L.run_llm(ctx, [f for f in fis if f.field_name == "key_risk_phrases"])
    assert (
        rows["key_risk_phrases"].value_json["reason_code"] == "SOURCE_SECTION_MISSING"
    )


def test_tries_and_raw_saved_per_attempt(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(500, content=b"boom")
        return httpx.Response(200, content=_body(NOT_FOUND))

    ctx = _ctx(tmp_path / "work", monkeypatch, handler, budget=1.0)
    raw = tmp_path / "raw"
    _, summary = L.run_llm(ctx, _fis()[:1], raw)
    tries = summary["principal_loss_notice"]["tries"]
    assert [t["reason_code"] for t in tries] == ["CALL_FAILED", "NOT_IN_DOCUMENT"]
    assert (raw / "principal_loss_notice" / "attempt-1.json").read_bytes() == b"boom"
    assert (raw / "principal_loss_notice" / "attempt-2.json").exists()
    assert L.report(ctx, summary)["max_attempts"] == 2
