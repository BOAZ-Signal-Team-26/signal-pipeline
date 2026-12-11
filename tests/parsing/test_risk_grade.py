import io
import zipfile
from pathlib import Path

import pytest

from signal_pipeline.parsing import risk_grade
from signal_pipeline.parsing.risk_grade import cover_grade, document_grade, pdf_grade


def wrap(body: str) -> str:
    return f"<html><body><table><tr><td>{body}</td></tr></table></body></html>"


def test_bracket_notation() -> None:
    assert cover_grade(wrap("투자위험등급 <b>2등급[ 높은 위험 ]</b>")) == (2, None)


def test_paren_notation_and_entities() -> None:
    assert cover_grade(wrap("투자&nbsp;위험&nbsp;등급 1등급(매우&nbsp;위험)")) == (
        1,
        None,
    )


def test_same_grade_twice_is_one_grade() -> None:
    assert cover_grade(wrap("3등급[다소 높은 위험] … 3등급[다소 높은 위험]")) == (
        3,
        None,
    )


def test_umbrella_subfund_grades() -> None:
    html = wrap("투자위험등급: 하위펀드별 위험등급 참조")
    assert cover_grade(html) == (None, "UMBRELLA_SUBFUND_GRADES")


def test_two_grades() -> None:
    html = wrap("A클래스 2등급[높은 위험] B클래스 3등급[다소 높은 위험]")
    assert cover_grade(html) == (None, "MULTIPLE_GRADES")


def test_no_grade_text() -> None:
    assert cover_grade(wrap("집합투자증권 투자설명서")) == (None, "NO_GRADE_TEXT")


def test_grade_number_out_of_range_is_ignored() -> None:
    assert cover_grade(wrap("7등급[없는 등급]")) == (None, "NO_GRADE_TEXT")


def test_two_digit_number_is_not_read_as_last_digit() -> None:
    assert cover_grade(wrap("12등급[범위 밖 등급]")) == (None, "NO_GRADE_TEXT")
    assert cover_grade(wrap("12등급[범위 밖] 2등급[높은 위험]")) == (2, None)


def test_umbrella_notice_wins_over_one_subfund_grade() -> None:
    html = wrap("하위펀드별 위험등급 참조. A하위펀드 2등급[높은 위험]")
    assert cover_grade(html) == (None, "UMBRELLA_SUBFUND_GRADES")


def test_pdf_reads_classified_sentence_when_grade_box_is_image() -> None:
    text = "실제 수익률 변동성을 감안하여 2등급으로 분류하였습니다."
    assert pdf_grade(text) == (2, None)
    assert pdf_grade("3등급[다소 높은 위험] 1등급으로 분류") == (3, None)
    assert pdf_grade("2등급으로 분류 … 3 등급으로 분류") == (None, "MULTIPLE_GRADES")
    assert pdf_grade("6등급 중 1등급에 해당") == (None, "NO_GRADE_TEXT")


def put_cover(root: Path, text: str) -> str:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("d.xml", f"<DOCUMENT><P>{text}</P></DOCUMENT>")
    (root / "cover.zip").write_bytes(buffer.getvalue())
    return "cover.zip"


@pytest.fixture
def pdf_text(monkeypatch: pytest.MonkeyPatch):
    texts: dict[str, str | None] = {}
    monkeypatch.setattr(risk_grade, "pdf_head_text", lambda path: texts[path.name])
    return texts


def test_cover_xml_grade_is_used_first(tmp_path: Path, pdf_text) -> None:
    cover = put_cover(tmp_path, "투자위험등급 2등급[높은 위험]")
    pdf_text["body.pdf"] = "3등급[다소 높은 위험]"
    assert document_grade(tmp_path, cover, "body.pdf") == (2, None, cover)


def test_correction_cover_with_old_grade_falls_back_to_pdf(
    tmp_path: Path, pdf_text
) -> None:
    # 정정본 표지 XML: 정정 전 2등급과 정정 후 1등급이 함께 있다
    cover = put_cover(tmp_path, "변경전 2등급[높은 위험] 변경후 1등급[매우 높은 위험]")
    pdf_text["body.pdf"] = "투자위험등급 1등급[매우 높은 위험]"
    assert document_grade(tmp_path, cover, "body.pdf") == (1, None, "body.pdf")
    pdf_text["body.pdf"] = "등급 표기 없음"
    assert document_grade(tmp_path, cover, "body.pdf") == (
        None,
        "MULTIPLE_GRADES",
        cover,
    )


def test_no_cover_xml_uses_pdf(tmp_path: Path, pdf_text) -> None:
    pdf_text["body.pdf"] = "감안하여 4등급으로 분류하였습니다"
    assert document_grade(tmp_path, None, "body.pdf") == (4, None, "body.pdf")
    pdf_text["body.pdf"] = None  # 깨진 PDF
    assert document_grade(tmp_path, None, "body.pdf") == (None, "PDF_UNREADABLE", "")
    assert document_grade(tmp_path, None, None) == (None, "NO_COVER", "")


def test_umbrella_cover_does_not_fall_back(tmp_path: Path, pdf_text) -> None:
    cover = put_cover(tmp_path, "하위펀드별 위험등급 참조")
    assert document_grade(tmp_path, cover, "body.pdf") == (
        None,
        "UMBRELLA_SUBFUND_GRADES",
        cover,
    )
