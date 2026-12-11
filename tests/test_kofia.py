from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from signal_pipeline.collectors.kofia import (
    Announcement,
    Attachment,
    KofiaClient,
    KofiaIndex,
    body_candidates,
    complete_response,
    list_windows,
    normalize_name,
    parse_attachments,
    parse_list,
    ssl_context,
)


def row(
    day: str = "20261001",
    name: str = "테스트증권투자신탁1호[주식]",
    code: str = "K55105EQ8482",
    title: str = "투자설명서",
    company: str = "C1",
    parent: str | None = None,
) -> str:
    return (
        f"<list><standardDt>{day}</standardDt><uFundNm>{name}</uFundNm>"
        f"<standardCd>{code}</standardCd><companyCd>{company}</companyCd><txCd>T1</txCd>"
        f"<txVsn>1</txVsn><seq>1</seq><announceTtl>{title}</announceTtl>"
        f"<tmpV1>{parent or code}</tmpV1></list>"
    )


def list_xml(*rows: str, total: int | None = None) -> str:
    count = len(rows) if total is None else total
    return (
        '<?xml version="1.0" encoding="UTF-8"?><root><message><DISFTimeAnnListDTO>'
        f"<dbio_total_count_>{count}</dbio_total_count_>{''.join(rows)}"
        "</DISFTimeAnnListDTO></message></root>\n"
    )


def index(*rows: str) -> KofiaIndex:
    return KofiaIndex(parse_list(list_xml(*rows)))


def test_complete_response_checks_end_tag_and_row_count() -> None:
    assert complete_response(list_xml(row(), row()))
    assert not complete_response(list_xml(row(), row())[:-30])  # 잘린 응답
    assert not complete_response(list_xml(row(), total=2))  # 건수 불일치
    assert not complete_response("<root></root>")  # 건수 태그 없음
    assert complete_response(list_xml())  # 건수 0인 정상 빈 목록


def test_parse_list_reads_fields_and_unescapes() -> None:
    [ann] = parse_list(list_xml(row(name="A&amp;B펀드")))
    assert ann.fund_name == "A&B펀드"
    assert ann.fund_code == "EQ848"  # 표준코드 7~11번째 자리
    assert ann.day == date(2026, 10, 1)
    assert KofiaIndex([ann]).rows == [ann]


def test_normalize_name() -> None:
    assert normalize_name("테스트 증권투자신탁 1호[주식]") == normalize_name(
        "테스트증권투자신탁1(주식)"
    )
    assert normalize_name("A&amp;B") == "A&B"


def test_find_by_fund_code_first() -> None:
    idx = index(row(name="금투협 이름이 다른 펀드"))
    match = idx.find("EQ848", "DART 이름", date(2026, 10, 1))
    assert match.by == "code" and match.announcement is not None


def test_find_by_name_when_code_missing_or_not_found() -> None:
    idx = index(row(code="KR5101AA0001", parent="KR5101AA0001"))
    assert idx.find(None, "테스트증권투자신탁1호[주식]", date(2026, 10, 3)).by == "name"
    assert (
        idx.find("ZZ999", "테스트증권투자신탁1(주식)", date(2026, 10, 3)).by == "name"
    )


def test_find_requires_date_within_seven_days() -> None:
    idx = index(row(day="20261001"))
    assert idx.find("EQ848", "", date(2026, 10, 8)).announcement is not None
    missed = idx.find("EQ848", "", date(2026, 10, 9))
    assert missed.announcement is None and missed.reason == "NOT_FOUND"


def test_name_match_skips_class_rows_and_other_titles() -> None:
    idx = index(
        row(name="└▶테스트증권투자신탁1호[주식] C", code="K55105EQ8490"),
        row(name="다른펀드", title="자산운용보고서"),
    )
    assert (
        idx.find(None, "테스트증권투자신탁1호[주식] C", date(2026, 10, 1)).announcement
        is None
    )
    assert idx.find(None, "다른펀드", date(2026, 10, 1)).announcement is None


def test_closest_day_wins_and_ties_are_not_chosen() -> None:
    idx = index(row(day="20261001", company="C1"), row(day="20261004", company="C1"))
    match = idx.find("EQ848", "", date(2026, 10, 3))
    assert (
        match.announcement is not None and match.announcement.standard_dt == "20261004"
    )
    tie = index(row(company="C1"), row(company="C2"))
    ambiguous = tie.find("EQ848", "", date(2026, 10, 1))
    assert ambiguous.announcement is None and ambiguous.reason == "AMBIGUOUS"


def test_class_rows_of_same_announcement_are_one_bundle() -> None:
    # 모펀드 행과 클래스 행은 같은 첨부를 가리키므로 하나로 본다
    idx = index(
        row(code="K55105EQ8482", parent="K55105EQ8482"),
        row(name="└▶ C", code="K55105EQ8490", parent="K55105EQ8482"),
    )
    assert idx.find("EQ848", "", date(2026, 10, 1)).announcement is not None


def test_parse_attachments_and_body_candidates() -> None:
    def file(nm: str, orig: str) -> str:
        return (
            f"<list><fileNm>{nm}</fileNm><serverPath>/p</serverPath>"
            f"<originalFileNm>{orig}</originalFileNm></list>"
        )

    xml = (
        "<root><head><list><x>목록 머리</x></list></head><file>"
        + file("F1", "투자설명서_테스트.pdf")
        + file("F1", "투자설명서_테스트.pdf")
        + file("F2", "간이투자설명서_테스트.pdf")
        + file("F3", "투자설명서 정오표.pdf")
        + file("F4", "투자설명서 변경대비표.pdf")
        + file("F5", "집합투자규약.pdf")
        + "</file></root>"
    )
    found = parse_attachments(xml)
    assert [a.file_nm for a in found] == ["F1", "F1", "F2", "F3", "F4", "F5"]
    assert [a.file_nm for a in body_candidates(found)] == ["F1"]
    assert parse_attachments("<root></root>") == []


def test_list_windows_split_by_thirty_days() -> None:
    windows = list_windows(date(2026, 9, 1), date(2026, 10, 15))
    assert windows[0] == (date(2026, 9, 1), date(2026, 9, 30))
    assert windows[-1] == (date(2026, 10, 1), date(2026, 10, 15))
    assert list_windows(date(2026, 9, 1), date(2026, 9, 1)) == [
        (date(2026, 9, 1), date(2026, 9, 1))
    ]


def test_download_url_percent_encodes_each_value() -> None:
    att = Attachment("A B.pdf", "/dis/2026/10", "투자설명서_테스트&1.pdf")
    url = KofiaClient(None, None, None).download_url(att)  # type: ignore[arg-type]
    query = urlsplit(url).query
    assert "/" not in query and " " not in query and "투자" not in query
    assert parse_qs(query) == {
        "serverPath": ["/dis/2026/10"],
        "serverFileNm": ["A B.pdf"],
        "filename": ["투자설명서_테스트&1.pdf"],
    }


def test_ssl_context_adds_intermediate_cert() -> None:
    names = [
        dict(x[0] for x in c["subject"]).get("commonName")
        for c in ssl_context().get_ca_certs()
    ]
    assert "GlobalSign RSA OV SSL CA 2018" in names


@pytest.mark.parametrize("name", ["└▶A", "└ A"])
def test_class_row_marker(name: str) -> None:
    ann = Announcement(
        "20261001", name, "K55105EQ8482", "C", "T", "1", "1", "투자설명서", ""
    )
    assert ann.is_class_row
