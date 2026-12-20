"""축 4 고정 입력 재현(이슈 #140 완료 조건 2: 5,040칸 100% 일치)."""

import json
import os
from pathlib import Path

import pytest

from signal_pipeline.scoring import axis4_replay as RP
from signal_pipeline.scoring.axis4_rules import DocInput, LlmRow, SectionRow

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
