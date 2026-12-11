import io
import json
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

from signal_pipeline.collectors.dart import (
    TARGET_KINDS,
    DartCrawler,
    Kind,
    classify_report,
    cover_text,
    fund_code,
    fund_name,
)
from signal_pipeline.collectors.kofia import KofiaClient
from signal_pipeline.common.http import HttpClient
from signal_pipeline.common.runlog import RunLog
from signal_pipeline.common.state import Watermark
from signal_pipeline.common.storage import RawStore

DAY = date(2026, 10, 1)
RCEPT_NO = "20261001000001"
REPORT_NM = "[기재정정]투자설명서(집합투자증권)(테스트증권투자신탁1호[주식(A)])"


def cover_zip(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{RCEPT_NO}.xml", f"<DOCUMENT><P>{text}</P></DOCUMENT>")
    return buffer.getvalue()


def kofia_list(*rows: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><root><message><DISFTimeAnnListDTO>'
        f"<dbio_total_count_>{len(rows)}</dbio_total_count_>{''.join(rows)}"
        "</DISFTimeAnnListDTO></message></root>"
    ).encode()


ANN_ROW = (
    "<list><standardDt>20261001</standardDt><uFundNm>테스트증권투자신탁1(주식(A))</uFundNm>"
    "<standardCd>K55105EQ8482</standardCd><companyCd>C1</companyCd><txCd>T1</txCd>"
    "<txVsn>1</txVsn><seq>1</seq><announceTtl>투자설명서</announceTtl>"
    "<tmpV1>K55105EQ8482</tmpV1></list>"
)
DETAIL = (
    "<root><file><list><fileNm>F1</fileNm><serverPath>/p</serverPath>"
    "<originalFileNm>투자설명서_테스트.pdf</originalFileNm></list>"
    "<list><fileNm>F2</fileNm><serverPath>/p</serverPath>"
    "<originalFileNm>간이투자설명서_테스트.pdf</originalFileNm></list></file></root>"
).encode()


def dart_handler(cover: bytes, list_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("list.json"):
            if list_status != 200:
                return httpx.Response(list_status)
            item = {
                "rcept_no": RCEPT_NO,
                "report_nm": REPORT_NM,
                "rcept_dt": "20261001",
            }
            body = {"status": "000", "total_page": 1, "list": [item]}
            return httpx.Response(200, json=body)
        return httpx.Response(200, content=cover)  # document.xml

    return handler


def kofia_handler(list_body: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        if request.method == "GET":
            return httpx.Response(200, content=b"%PDF-1.4 test")
        return httpx.Response(
            200, content=DETAIL if b"DISFtimeDetSO" in request.content else list_body
        )

    return handler


def make_crawler(tmp_path: Path, dart, kofia) -> DartCrawler:
    def client(handler) -> HttpClient:
        return HttpClient(
            "test",
            min_interval=0,
            backoff_base=0,
            transport=httpx.MockTransport(handler),
        )

    store = RawStore(tmp_path)
    log = RunLog(tmp_path, baseline_date=DAY.isoformat(), config={})
    return DartCrawler(
        client(dart), store, log, "K", 10, KofiaClient(client(kofia), store, log)
    )


@pytest.mark.parametrize(
    ("report_nm", "kind", "correction"),
    [
        (
            "투자설명서(집합투자증권)(NH-Amundi성장주도코리아50증권투자신탁[채권혼합])",
            Kind.PROSPECTUS,
            False,
        ),
        (
            "[기재정정]투자설명서(집합투자증권)(베어링독일성장펀드)",
            Kind.PROSPECTUS,
            True,
        ),
        (
            "[기재정정]일괄신고서(집합투자증권-회사형)(핌코펀드:글로벌인베스터즈시리즈피엘씨)",
            Kind.SHELF,
            True,
        ),
        (
            "[기재정정]증권신고서(집합투자증권-신탁형)(신한지수연계증권투자신탁SEK-70호)",
            Kind.REGISTRATION,
            True,
        ),
        ("증권발행실적보고서(집합투자증권)(어느펀드)", Kind.OTHER, False),
        ("[첨부정정]투자설명서(집합투자증권)(어느펀드)", Kind.PROSPECTUS, True),
    ],
)
def test_classify_report(report_nm: str, kind: Kind, correction: bool) -> None:
    assert classify_report(report_nm) == (kind, correction)


def test_fund_name_keeps_inner_parentheses() -> None:
    assert fund_name(REPORT_NM) == "테스트증권투자신탁1호[주식(A)]"
    assert fund_name("투자설명서(집합투자증권)(A(B)C)") == "A(B)C"
    assert fund_name("증권발행실적보고서") == ""


def test_fund_code_from_cover_zip() -> None:
    assert fund_code(cover_zip("(펀드코드 : EQ848 )")) == "EQ848"
    assert fund_code(cover_zip("펀드 코드：AB12C")) == "AB12C"
    assert fund_code(cover_zip("코드 없음")) is None
    assert fund_code(b"not a zip") is None


def test_corrupt_deflate_data_reads_as_no_cover() -> None:
    # 시작 바이트는 ZIP이라 저장되지만 압축 데이터가 깨진 표지(PR #133 리뷰)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a.xml", "<P>(펀드코드 : EQ848 )</P>" * 50)
    data = bytearray(buffer.getvalue())
    start = (
        30
        + int.from_bytes(data[26:28], "little")
        + int.from_bytes(data[28:30], "little")
    )
    data[start] |= 0b110  # DEFLATE 블록 종류를 쓰지 않는 값(11)으로 바꿈
    assert cover_text(bytes(data)) == ""
    assert fund_code(bytes(data)) is None


def test_only_prospectus_is_crawled() -> None:
    # 신고서는 분류해 건수만 세고 요청하지 않음(10월 5일 결정)
    assert TARGET_KINDS == {Kind.PROSPECTUS}


def test_list_failure_is_recorded_and_fails_run(tmp_path: Path) -> None:
    # 목록 조회가 404로 끝나는 날: 그날 미완료, 요약에 기록, 실행은 실패(PR #47 리뷰)
    crawler = make_crawler(
        tmp_path, dart_handler(b"", list_status=404), kofia_handler(kofia_list())
    )
    mark = Watermark(tmp_path, "dart")
    assert crawler.run(DAY, DAY, mark) is False
    assert crawler.summary.list_failures == ["2026-10-01 PERMANENT_FAILED"]
    assert crawler.summary.days_done == []
    assert mark.load() is None


def test_body_pdf_comes_from_kofia_attachment(tmp_path: Path) -> None:
    cover = cover_zip("(펀드코드 : EQ848 )")
    crawler = make_crawler(
        tmp_path, dart_handler(cover), kofia_handler(kofia_list(ANN_ROW))
    )
    mark = Watermark(tmp_path, "dart")
    assert crawler.run(DAY, DAY, mark) is True
    assert crawler.summary.body_matched_by == {"code": 1}
    assert mark.load() == DAY
    folder = tmp_path / "raw" / "dart" / RCEPT_NO
    assert (folder / "body_pdf__v1.pdf").read_bytes() == b"%PDF-1.4 test"
    meta = json.loads((folder / "body_pdf__v1.pdf.meta.json").read_text())
    # 간이투자설명서가 아닌 투자설명서를 골랐는지
    assert meta["file_name"] == "투자설명서_테스트.pdf"
    assert meta["origin"]["matched_by"] == "code"
    assert meta["origin"]["standardCd"] == "K55105EQ8482"
    assert not (folder / "viewer_tree__v1.html").exists()
    assert list(
        (tmp_path / "raw" / "kofia_disclosure" / "_list").glob("*/selectAnn__v1.xml")
    )


def test_cover_014_falls_back_to_fund_name(tmp_path: Path) -> None:
    error = b"<result><status>014</status><message>file not found</message></result>"
    crawler = make_crawler(
        tmp_path, dart_handler(error), kofia_handler(kofia_list(ANN_ROW))
    )
    assert crawler.run(DAY, DAY, Watermark(tmp_path, "dart")) is True
    assert crawler.summary.cover_xml_014 == [RCEPT_NO]
    assert crawler.summary.body_matched_by == {"name": 1}


def test_retryable_cover_failure_defers_body(tmp_path: Path) -> None:
    # 표지가 일시 실패면 이름으로 본문을 고르지 않고 다음 실행으로 미룬다(PR #133 리뷰)
    def dart(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("document.xml"):
            return httpx.Response(500)
        return dart_handler(b"")(request)

    detail_requests: list[bytes] = []

    def kofia(request: httpx.Request) -> httpx.Response:
        if b"DISFtimeDetSO" in request.content:
            detail_requests.append(request.content)
        return kofia_handler(kofia_list(ANN_ROW))(request)

    crawler = make_crawler(tmp_path, dart, kofia)
    mark = Watermark(tmp_path, "dart")
    assert crawler.run(DAY, DAY, mark) is True
    assert detail_requests == []
    assert crawler.summary.body_matched_by == {}
    assert not (tmp_path / "raw" / "dart" / RCEPT_NO / "body_pdf__v1.pdf").exists()
    assert mark.load() is None  # 그날은 완료되지 않음


def test_not_found_is_permanent_and_does_not_block_day(tmp_path: Path) -> None:
    crawler = make_crawler(
        tmp_path, dart_handler(cover_zip("")), kofia_handler(kofia_list())
    )
    mark = Watermark(tmp_path, "dart")
    assert crawler.run(DAY, DAY, mark) is True
    assert crawler.summary.body_not_found == [f"{RCEPT_NO} NOT_FOUND"]
    assert crawler.summary.body_pdf_new == 0
    assert mark.load() == DAY


def test_kofia_list_failure_stops_before_any_document(tmp_path: Path) -> None:
    # 목록 없이 진행하면 모든 문서가 「공시 없음」이 되어 워터마크가 잘못 전진한다
    seen: list[str] = []

    def dart(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(500)

    crawler = make_crawler(tmp_path, dart, kofia_handler(b"", status=404))
    mark = Watermark(tmp_path, "dart")
    assert crawler.run(DAY, DAY, mark) is False
    assert crawler.summary.list_failures == ["kofia PERMANENT_FAILED"]
    assert seen == [] and mark.load() is None


def test_truncated_kofia_list_is_not_used(tmp_path: Path) -> None:
    crawler = make_crawler(
        tmp_path, dart_handler(b""), kofia_handler(kofia_list(ANN_ROW)[:-20])
    )
    assert crawler.run(DAY, DAY, Watermark(tmp_path, "dart")) is False
    assert crawler.summary.list_failures == ["kofia RETRYABLE_FAILED"]
