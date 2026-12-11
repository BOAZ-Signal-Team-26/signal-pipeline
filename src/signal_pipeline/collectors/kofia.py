"""금투협 전자공시에서 투자설명서 공시를 찾고 첨부 PDF를 받는다(이슈 #132).

DART 공개 뷰어(dart.fss.or.kr)가 AWS 출발 연결에 응답하지 않아, DART 투자설명서의 본문 PDF를
금투협 공시 첨부에서 받는다. 9월 표본 15건 중 14건이 DART 본문 PDF와 sha256이 같았다.
호출 형식은 docs/data-sources.md 「금투협 전자공시」.

- 공시 목록은 한 번에 1년 미만만 주고, 넘기면 오류 없이 0행을 준다. 1개월 단위로 나눠 받는다
- 응답이 `</root>`로 끝나고 `dbio_total_count_`와 `<list>` 행 수가 같을 때만 쓴다(잘린 응답 방지)
- 다운로드 서버(disdown)는 중간 인증서를 보내지 않는다. 검증을 끄지 않고
  certs/의 GlobalSign 중간 인증서(발급자 주소에서 받아 GlobalSign 루트로 검증한 것)를 더해 쓴다
- curl 기본 User-Agent에는 응답하지 않는다. 수집기 User-Agent에는 응답한다(12월 11일 확인)
"""

from __future__ import annotations

import html
import re
import ssl
import urllib.parse
from dataclasses import dataclass
from datetime import date, timedelta
from importlib.resources import files

import httpx

from signal_pipeline.common.http import FetchResult, HttpClient, Outcome
from signal_pipeline.common.runlog import RunLog
from signal_pipeline.common.storage import RawStore

SOURCE = "kofia_disclosure"
SERVICE_URL = "https://dis.kofia.or.kr/proframeWeb/XMLSERVICES/"
DOWNLOAD_URL = "https://disdown.kofia.or.kr/COMFSFileDownload.jsp"
SERVICE_HEADERS = {
    "Content-Type": "text/xml; charset=UTF-8",
    "Referer": "https://dis.kofia.or.kr/websquare/index.jsp",
}
DOWNLOAD_HEADERS = {"Referer": "https://dis.kofia.or.kr/"}
INTERMEDIATE_CERT = "globalsign_rsa_ov_ssl_ca_2018.pem"

LIST_WINDOW_DAYS = (
    30  # 한 요청 1년 미만. 1개월 응답이 약 6MB라 1개월 단위(docs/data-sources.md)
)
MATCH_DAYS = (
    7  # DART 접수일과 금투협 공시일 차이 허용. 9월 실측에서 짝 230건 중 222건이 같은 날
)
PROSPECTUS = "투자설명서"
# 투자설명서 첨부와 함께 붙는 다른 파일. 파일 이름에 이 말이 있으면 본문 후보에서 뺀다
NOT_BODY = ("간이", "정오표", "대비표")

LIST_BODY = """<?xml version="1.0" encoding="utf-8"?>
<message><proframeHeader><pfmAppName>FS-DIS2</pfmAppName><pfmSvcName>DISFundFTimeAnnSO</pfmSvcName><pfmFnName>selectAnn</pfmFnName></proframeHeader><systemHeader></systemHeader>
<DISFTimeAnnInsDTO><uGb>1</uGb><vStrtDt>{start}</vStrtDt><vEndDt>{end}</vEndDt><uCdList></uCdList><gbOption>S</gbOption><uRptList></uRptList><tsCd></tsCd><uRptAllYN>1</uRptAllYN><companyCd></companyCd></DISFTimeAnnInsDTO></message>"""

DETAIL_BODY = """<?xml version="1.0" encoding="utf-8"?>
<message><proframeHeader><pfmAppName>FS-DIS2</pfmAppName><pfmSvcName>DISFtimeDetSO</pfmSvcName><pfmFnName>select</pfmFnName></proframeHeader><systemHeader></systemHeader>
<DISFtimeDetOutputListDTO><companyCd>{company_cd}</companyCd><standardDt>{standard_dt}</standardDt><standardCd>{standard_cd}</standardCd><txCd>{tx_cd}</txCd><txVsn>{tx_vsn}</txVsn><uGb>F</uGb><seq>{seq}</seq></DISFtimeDetOutputListDTO></message>"""


def ssl_context() -> ssl.SSLContext:
    """기본 루트 인증서 + GlobalSign 중간 인증서. disdown 서버의 빠진 체인을 채운다."""
    context = httpx.create_ssl_context()
    cert = files("signal_pipeline").joinpath("certs", INTERMEDIATE_CERT)
    context.load_verify_locations(cadata=cert.read_text("ascii"))
    return context


def _tag(block: str, name: str) -> str:
    match = re.search(rf"<{name}>(.*?)</{name}>", block, re.DOTALL)
    return html.unescape(match.group(1).strip()) if match else ""


def normalize_name(name: str) -> str:
    """펀드 이름 비교용. 공백·괄호·숫자 뒤 「호」를 지운다. 예: 「1호[주식]」와 「1(주식)」이 같아진다."""
    name = re.sub(r"(\d)호", r"\1", html.unescape(name))
    return re.sub(r"[\s\[\]()]", "", name)


@dataclass(frozen=True)
class Announcement:
    """공시 목록 한 행. 수시공시는 모펀드 1행 + 클래스 여러 행이 같은 첨부를 가리킨다."""

    standard_dt: str
    fund_name: str
    standard_cd: str
    company_cd: str
    tx_cd: str
    tx_vsn: str
    seq: str
    title: str
    parent_cd: str  # tmpV1. 수시공시에서는 모펀드 코드

    @property
    def fund_code(self) -> str:
        """표준코드 7~11번째 자리. DART 표지의 「펀드코드」 5자리와 같다(K55·KR5 체계 모두)."""
        return self.standard_cd[6:11]

    @property
    def is_class_row(self) -> bool:
        return self.fund_name.startswith("└")

    @property
    def bundle(self) -> tuple[str, str, str, str]:
        """같은 첨부를 가리키는 행 묶음. 문서 자연키(docs/data-model.md 「문서와 소스별 키」)."""
        return (self.company_cd, self.standard_dt, self.title, self.parent_cd)

    @property
    def day(self) -> date:
        return date(
            int(self.standard_dt[:4]),
            int(self.standard_dt[4:6]),
            int(self.standard_dt[6:8]),
        )


@dataclass(frozen=True)
class Attachment:
    file_nm: str  # 서버 저장명
    server_path: str
    original_name: str  # 사람이 보는 파일명


def complete_response(xml: str) -> bool:
    """잘리지 않은 응답인가. 끝 태그가 있고, 전체 건수 태그가 있고, 건수가 행 수와 같아야 한다."""
    if not xml.rstrip().endswith("</root>"):
        return False
    total = re.search(r"<dbio_total_count_>(\d+)</dbio_total_count_>", xml)
    return total is not None and int(total.group(1)) == xml.count("<list>")


def parse_list(xml: str) -> list[Announcement]:
    rows = []
    for block in re.findall(r"<list>(.*?)</list>", xml, re.DOTALL):
        rows.append(
            Announcement(
                standard_dt=_tag(block, "standardDt"),
                fund_name=_tag(block, "uFundNm"),
                standard_cd=_tag(block, "standardCd"),
                company_cd=_tag(block, "companyCd"),
                tx_cd=_tag(block, "txCd"),
                tx_vsn=_tag(block, "txVsn"),
                seq=_tag(block, "seq"),
                title=_tag(block, "announceTtl"),
                parent_cd=_tag(block, "tmpV1"),
            )
        )
    return rows


def parse_attachments(xml: str) -> list[Attachment]:
    start = xml.find("<file>")
    if start < 0:
        return []
    found = []
    for block in re.findall(r"<list>(.*?)</list>", xml[start:], re.DOTALL):
        name = _tag(block, "fileNm")
        if name:
            found.append(
                Attachment(
                    name, _tag(block, "serverPath"), _tag(block, "originalFileNm")
                )
            )
    return found


def body_candidates(attachments: list[Attachment]) -> list[Attachment]:
    """투자설명서 본문 후보. 간이투자설명서·정오표·변경대비표는 뺀다. 같은 파일은 한 번만."""
    seen: dict[str, Attachment] = {}
    for a in attachments:
        if PROSPECTUS in a.original_name and not any(
            w in a.original_name for w in NOT_BODY
        ):
            seen.setdefault(a.file_nm, a)
    return list(seen.values())


@dataclass(frozen=True)
class Match:
    announcement: Announcement | None
    by: str  # "code" | "name" | ""
    reason: str | None = None  # 못 찾았을 때: NOT_FOUND | AMBIGUOUS


class KofiaIndex:
    """투자설명서 공시 행 색인. DART 문서 하나에 금투협 공시 묶음 하나를 잇는다.

    1. DART 표지 XML의 펀드코드가 있으면 표준코드 7~11번째 자리가 같은 행
    2. 없거나 못 찾으면 정규화한 펀드 이름이 완전히 같은 모펀드 행
    두 경우 모두 공시일이 접수일 ±7일 안이고, 가장 가까운 날의 묶음이 하나일 때만 잇는다.
    가까운 묶음이 둘 이상이면 고르지 않는다(docs/data-model.md 「충돌 시 임의 선택 금지」).
    """

    def __init__(self, rows: list[Announcement]) -> None:
        self.rows = [r for r in rows if PROSPECTUS in r.title]

    def _pick(self, rows: list[Announcement], day: date, by: str) -> Match | None:
        near = [r for r in rows if abs((r.day - day).days) <= MATCH_DAYS]
        if not near:
            return None
        best = min(abs((r.day - day).days) for r in near)
        bundles = {r.bundle: r for r in near if abs((r.day - day).days) == best}
        if len(bundles) > 1:
            return Match(None, by, "AMBIGUOUS")
        return Match(next(iter(bundles.values())), by)

    def find(self, fund_code: str | None, fund_name: str, day: date) -> Match:
        if fund_code:
            match = self._pick(
                [r for r in self.rows if r.fund_code == fund_code], day, "code"
            )
            if match is not None:
                return match
        name = normalize_name(fund_name)
        match = self._pick(
            [
                r
                for r in self.rows
                if not r.is_class_row and normalize_name(r.fund_name) == name
            ],
            day,
            "name",
        )
        return match or Match(None, "", "NOT_FOUND")


def list_windows(start: date, end: date) -> list[tuple[date, date]]:
    windows = []
    current = start
    while current <= end:
        last = min(current + timedelta(days=LIST_WINDOW_DAYS - 1), end)
        windows.append((current, last))
        current = last + timedelta(days=1)
    return windows


class KofiaClient:
    def __init__(self, client: HttpClient, store: RawStore, log: RunLog) -> None:
        self.client, self.store, self.log = client, store, log
        self.index = KofiaIndex([])

    def load(self, start: date, end: date) -> Outcome:
        """start~end 공시 목록을 받아 색인을 만든다. 하나라도 실패하면 그 결과를 돌려준다."""
        rows: list[Announcement] = []
        for first, last in list_windows(start, end):
            a, b = first.strftime("%Y%m%d"), last.strftime("%Y%m%d")
            result = self.client.post(
                SERVICE_URL,
                LIST_BODY.format(start=a, end=b).encode("utf-8"),
                headers=SERVICE_HEADERS,
            )
            request_key = f"selectAnn:{a}-{b}"
            if result.outcome is not Outcome.SUCCESS:
                return self.log.log_fetch(
                    result, source=SOURCE, request_key=request_key
                )
            content = result.content or b""
            xml = content.decode("utf-8", "replace")
            if not complete_response(xml):
                return self.log.log_fetch(
                    result,
                    source=SOURCE,
                    request_key=request_key,
                    final_outcome=Outcome.RETRYABLE_FAILED,
                    final_error="응답이 잘림(</root> 없음, 건수 태그 없음 또는 건수 불일치)",
                )
            found = parse_list(xml)
            stored = self.store.save(
                SOURCE,
                f"_list/{first.isoformat()}_{last.isoformat()}",
                "api_response",
                "xml",
                content,
                {
                    "endpoint": result.endpoint,
                    "run_id": self.log.run_id,
                    "source_fields": {"vStrtDt": a, "vEndDt": b, "uGb": "1"},
                },
                name="selectAnn",
            )
            self.log.log_object(
                stored, source=SOURCE, file_role="api_response", document_key=None
            )
            self.log.log_fetch(
                result,
                source=SOURCE,
                request_key=request_key,
                storage_path=stored.storage_path,
                result_count=len(found),
            )
            rows += found
        self.index = KofiaIndex(rows)
        return Outcome.SUCCESS

    def attachments(
        self, ann: Announcement, document_key: str
    ) -> tuple[list[Attachment], Outcome]:
        body = DETAIL_BODY.format(
            company_cd=ann.company_cd,
            standard_dt=ann.standard_dt,
            standard_cd=ann.standard_cd,
            tx_cd=ann.tx_cd,
            tx_vsn=ann.tx_vsn,
            seq=ann.seq,
        )
        result = self.client.post(
            SERVICE_URL, body.encode("utf-8"), headers=SERVICE_HEADERS
        )
        request_key = f"DISFtimeDetSO:{ann.company_cd}:{ann.standard_dt}:{ann.standard_cd}:{ann.tx_cd}"
        if result.outcome is not Outcome.SUCCESS:
            outcome = self.log.log_fetch(
                result,
                source=SOURCE,
                request_key=request_key,
                document_key=document_key,
            )
            return [], outcome
        xml = (result.content or b"").decode("utf-8", "replace")
        if not xml.rstrip().endswith("</root>"):
            outcome = self.log.log_fetch(
                result,
                source=SOURCE,
                request_key=request_key,
                document_key=document_key,
                final_outcome=Outcome.RETRYABLE_FAILED,
                final_error="응답이 잘림(</root> 없음)",
            )
            return [], outcome
        found = parse_attachments(xml)
        self.log.log_fetch(
            result,
            source=SOURCE,
            request_key=request_key,
            document_key=document_key,
            result_count=len(found),
        )
        return found, Outcome.SUCCESS

    def download_url(self, att: Attachment) -> str:
        # 세 값을 각각 quote(safe="")로 인코딩. 한글 파일명을 그대로 붙이면 실패한다(docs/data-sources.md)
        values = (att.server_path, att.file_nm, att.original_name)
        path, name, original = (urllib.parse.quote(v, safe="") for v in values)
        return (
            f"{DOWNLOAD_URL}?serverPath={path}&serverFileNm={name}&filename={original}"
        )

    def download(self, att: Attachment) -> FetchResult:
        return self.client.fetch(self.download_url(att), headers=DOWNLOAD_HEADERS)
