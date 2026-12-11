"""DART 펀드공시 크롤러 (이슈 #45, 본문 출처 변경 이슈 #132).

수집 경로와 규칙은 docs/data-sources.md 「DART」, 원본 보관은 docs/storage-and-failure-rules.md.

처리 흐름 (접수일 하루씩, 오름차순)
0. 실행 시작 때 금투협 투자설명서 공시 목록(시작일 7일 전 ~ 끝일 7일 뒤)을 받아 색인을 만든다
1. list_stream: OPEN DART list.json(pblntf_ty=G)을 100건씩 받아 report_nm으로 분류
2. 투자설명서(정정본 포함)만 받는다: 표지 XML(OPEN DART document.xml) + 본문 PDF(금투협 공시 첨부)
   - 본문 PDF는 DART 공개 뷰어(dart.fss.or.kr)가 AWS 출발 연결에 응답하지 않아 금투협에서 받는다(이슈 #132)
   - 금투협 공시는 표지 XML의 펀드코드로 찾고, 없거나 못 찾으면 펀드 이름으로 찾는다(collectors/kofia.py)
   - 못 찾은 문서는 영구 실패로 기록하고 넘어간다. 룩백으로 그날을 다시 처리할 때 다시 찾는다
   증권신고서·일괄신고서는 건수만 세고 요청하지 않는다. 목록 응답(api_response)에는 남는다.
   현재 설계에서 점수 계산에 쓰이지 않고, 첫 실행에서 요청의 약 절반을 차지했음(10월 5일 결정)
3. 그날 문서를 빠짐없이 처리하면 워터마크를 그날로 전진. 실패가 남은 날 이후로는 전진하지 않음

실행
    uv run --env-file .env python -m signal_pipeline.collectors.dart --from 2026-08-25 --max-pdf 500
"""

from __future__ import annotations

import argparse
import html
import io
import json
import os
import re
import sys
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from signal_pipeline.collectors.kofia import DOWNLOAD_URL as KOFIA_DOWNLOAD_URL
from signal_pipeline.collectors.kofia import (
    MATCH_DAYS,
    KofiaClient,
    body_candidates,
    ssl_context,
)
from signal_pipeline.common.http import HttpClient, Outcome
from signal_pipeline.common.runlog import RunLog
from signal_pipeline.common.state import Watermark
from signal_pipeline.common.storage import RawStore, encode_source_key, is_pdf, is_zip

SOURCE = "dart"
CRAWLER_VERSION = "dart-crawler 0.3"
USER_AGENT = (
    "BOAZ-Signal-crawler/0.1 (+https://github.com/BOAZ-Signal-Team-26/signal-pipeline)"
)
KST = ZoneInfo("Asia/Seoul")

LIST_URL = "https://opendart.fss.or.kr/api/list.json"
DOC_URL = "https://opendart.fss.or.kr/api/document.xml"
PAGE_COUNT = 100  # OPEN DART 페이지당 최대 건수
LIST_FOLDER = "_list"  # 목록 응답 폴더. 14자리 접수번호 폴더와 섞이지 않게 `_`로 시작

# OPEN DART 응답 status (개발가이드 「공시검색」 메시지 설명, 10월 5일 확인)
STATUS_OUTCOME = {
    "000": Outcome.SUCCESS,
    "013": Outcome.EMPTY,  # 조회된 데이타가 없습니다
    "014": Outcome.PERMANENT_FAILED,  # 파일이 존재하지 않습니다 (재시도해도 같음)
    "010": Outcome.CONFIG_ERROR,  # 등록되지 않은 키
    "011": Outcome.CONFIG_ERROR,  # 사용할 수 없는 키
    "012": Outcome.CONFIG_ERROR,  # 접근할 수 없는 IP
    "901": Outcome.CONFIG_ERROR,  # 계정 개인정보 보유기간 만료
    "020": Outcome.RATE_LIMITED,  # 요청 제한 초과
    "800": Outcome.RETRYABLE_FAILED,  # 시스템 점검
    "900": Outcome.RETRYABLE_FAILED,  # 정의되지 않은 오류
}
STOP_OUTCOMES = {Outcome.CONFIG_ERROR, Outcome.RATE_LIMITED}


class Kind(StrEnum):
    PROSPECTUS = "투자설명서"
    REGISTRATION = "증권신고서"
    SHELF = "일괄신고서"
    OTHER = "대상 아님"


TARGET_KINDS = {Kind.PROSPECTUS}
# 뷰어 트리·표지 HTML은 DART 공개 뷰어에서만 받을 수 있어 받지 않는다(이슈 #132). 이전에 받은 파일은 그대로 둔다
REQUIRED_ROLES = ["cover_xml", "body_pdf"]
EXT = {
    "cover_xml": "zip",
    "body_pdf": "pdf",
}
# 표지 XML의 「(펀드코드 : EQ848 )」. 금투협 표준코드 7~11번째 자리와 같다
FUND_CODE = re.compile(r"펀드\s*코드\s*[:：]\s*([0-9A-Z]{5})")


def classify_report(report_nm: str) -> tuple[Kind, bool]:
    """report_nm → (문서 종류, 정정본 여부). 예: 「[기재정정]투자설명서(집합투자증권)(…)」."""
    correction = report_nm.startswith("[")
    base = re.sub(r"^(\[[^\]]*\])+", "", report_nm).strip()
    for kind in (Kind.PROSPECTUS, Kind.REGISTRATION, Kind.SHELF):
        if base.startswith(kind.value):
            return kind, correction
    return Kind.OTHER, correction


def fund_name(report_nm: str) -> str:
    """「[기재정정]투자설명서(집합투자증권)(펀드명)」의 펀드명. 펀드명 안의 괄호는 그대로 둔다."""
    base = re.sub(r"^(\[[^\]]*\])+", "", report_nm).strip()
    match = re.match(r"[^(]*\([^()]*\)\((.*)\)\s*$", base)
    return match.group(1) if match else ""


def cover_text(content: bytes) -> str:
    """표지 XML zip 안 XML의 태그를 지운 글자. zip이나 압축 데이터가 깨졌으면 빈 문자열."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            raw = archive.read(archive.namelist()[0]).decode("utf-8", "replace")
    except (zipfile.BadZipFile, zlib.error, EOFError, IndexError, KeyError):
        return ""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def fund_code(content: bytes) -> str | None:
    match = FUND_CODE.search(cover_text(content))
    return match.group(1) if match else None


@dataclass
class DocResult:
    complete: bool = True  # 재시도로 고칠 수 있는 실패가 없으면 True
    new_pdf: bool = False
    new_any: bool = False
    skipped: bool = False
    stop: Outcome | None = None


@dataclass
class Summary:
    days_done: list[str] = field(default_factory=list)
    kinds: Counter[str] = field(default_factory=Counter)
    documents_skipped: int = 0
    documents_new: int = 0
    body_pdf_new: int = 0
    cover_xml_014: list[str] = field(default_factory=list)
    body_matched_by: Counter[str] = field(default_factory=Counter)
    body_not_found: list[str] = field(default_factory=list)
    permanent_failures: list[str] = field(default_factory=list)
    list_failures: list[str] = field(default_factory=list)
    lookback_new: list[str] = field(default_factory=list)
    stopped_by: str | None = None


class DartCrawler:
    def __init__(
        self,
        client: HttpClient,
        store: RawStore,
        log: RunLog,
        api_key: str,
        max_pdf: int,
        kofia: KofiaClient,
    ) -> None:
        self.client, self.store, self.log = client, store, log
        self.kofia = kofia
        self.api_key = api_key
        self.max_pdf = max_pdf
        self.summary = Summary()

    # ---- 요청·저장 공통 ----

    def _save(self, rcept_no: str, role: str, content: bytes, meta: dict) -> str:
        stored = self.store.save(
            SOURCE,
            encode_source_key([rcept_no]),
            role,
            EXT[role],
            content,
            {"source_fields": {"rcept_no": rcept_no}, **meta},
        )
        self.log.log_object(
            stored, source=SOURCE, file_role=role, document_key=rcept_no
        )
        return stored.storage_path

    def _latest(self, rcept_no: str, role: str) -> Path | None:
        return self.store.latest(SOURCE, encode_source_key([rcept_no]), role, EXT[role])

    # ---- list_stream ----

    def list_stream(self, day: date) -> tuple[list[dict], Outcome]:
        items: list[dict] = []
        page = 1
        while True:
            ymd = day.strftime("%Y%m%d")
            params = {
                "crtfc_key": self.api_key,
                "bgn_de": ymd,
                "end_de": ymd,
                "pblntf_ty": "G",
                "page_no": str(page),
                "page_count": str(PAGE_COUNT),
            }
            result = self.client.fetch(LIST_URL, params=params)
            request_key = f"list.json:G:{ymd}:p{page}"
            if result.outcome is not Outcome.SUCCESS:
                return items, self.log.log_fetch(
                    result, source=SOURCE, request_key=request_key
                )
            data = json.loads(result.content or b"{}")
            status = str(data.get("status", ""))
            outcome = STATUS_OUTCOME.get(status, Outcome.PERMANENT_FAILED)
            rows = data.get("list", []) if outcome is Outcome.SUCCESS else []
            path = None
            if outcome is Outcome.SUCCESS:
                # 목록 페이지: raw/dart/_list/{접수일}/page-NNNN__v{n}.json
                # PR #43에 DART 목록 예시가 없어 스냅숏형 소스(data_go_fund) 모양을 따른 제안
                stored = self.store.save(
                    SOURCE,
                    f"{LIST_FOLDER}/{day.isoformat()}",
                    "api_response",
                    "json",
                    result.content or b"",
                    {
                        "endpoint": result.endpoint,
                        "run_id": self.log.run_id,
                        "source_fields": {
                            "pblntf_ty": "G",
                            "rcept_dt": ymd,
                            "page": page,
                        },
                    },
                    name=f"page-{page:04d}",
                )
                self.log.log_object(
                    stored, source=SOURCE, file_role="api_response", document_key=None
                )
                path = stored.storage_path
            self.log.log_fetch(
                result,
                source=SOURCE,
                request_key=request_key,
                storage_path=path,
                source_result_code=status,
                result_count=len(rows),
                final_outcome=outcome,
                final_error=None if outcome is Outcome.SUCCESS else data.get("message"),
            )
            if outcome is Outcome.EMPTY:
                return items, Outcome.SUCCESS
            if outcome is not Outcome.SUCCESS:
                return items, outcome
            items += rows
            if page >= int(data.get("total_page", 1)):
                return items, Outcome.SUCCESS
            page += 1

    # ---- 문서 단위 ----

    def cover_xml(self, rcept_no: str) -> Outcome:
        params = {"crtfc_key": self.api_key, "rcept_no": rcept_no}
        result = self.client.fetch(DOC_URL, params=params)
        request_key = f"document.xml:{rcept_no}"
        if result.outcome is not Outcome.SUCCESS:
            return self.log.log_fetch(
                result, source=SOURCE, request_key=request_key, document_key=rcept_no
            )
        content = result.content or b""
        if is_zip(content):
            path = self._save(
                rcept_no, "cover_xml", content, {"endpoint": result.endpoint}
            )
            return self.log.log_fetch(
                result,
                source=SOURCE,
                request_key=request_key,
                document_key=rcept_no,
                storage_path=path,
            )
        # zip이 아니면 오류 XML. 예: <status>014</status> 파일이 존재하지 않습니다
        status = re.search(rb"<status>(\d+)</status>", content)
        code = status.group(1).decode() if status else None
        outcome = STATUS_OUTCOME.get(code or "", Outcome.PERMANENT_FAILED)
        if code == "014":
            self.summary.cover_xml_014.append(rcept_no)
        return self.log.log_fetch(
            result,
            source=SOURCE,
            request_key=request_key,
            document_key=rcept_no,
            source_result_code=code,
            final_outcome=outcome,
            final_error=f"document.xml status {code}" if code else "zip 아님",
        )

    def body_pdf(self, item: dict) -> Outcome:
        """금투협 공시 첨부에서 투자설명서 PDF를 받아 이 접수번호의 body_pdf로 저장한다."""
        rcept_no = item["rcept_no"]
        cover = self._latest(rcept_no, "cover_xml")
        code = fund_code(cover.read_bytes()) if cover is not None else None
        name = fund_name(item.get("report_nm", ""))
        day = date.fromisoformat(f"{rcept_no[:4]}-{rcept_no[4:6]}-{rcept_no[6:8]}")
        match = self.kofia.index.find(code, name, day)
        if match.announcement is None:
            self.summary.body_not_found.append(f"{rcept_no} {match.reason}")
            return Outcome.PERMANENT_FAILED
        ann = match.announcement
        found, outcome = self.kofia.attachments(ann, rcept_no)
        if outcome is not Outcome.SUCCESS:
            return outcome
        candidates = body_candidates(found)
        if len(candidates) != 1:
            reason = "NO_BODY_FILE" if not candidates else "AMBIGUOUS_FILES"
            self.summary.body_not_found.append(f"{rcept_no} {reason}")
            return Outcome.PERMANENT_FAILED
        att = candidates[0]
        pdf = self.kofia.download(att)
        request_key = f"COMFSFileDownload:{rcept_no}"
        if pdf.outcome is not Outcome.SUCCESS:
            return self.log.log_fetch(
                pdf, source=SOURCE, request_key=request_key, document_key=rcept_no
            )
        content = pdf.content or b""
        if not is_pdf(content):  # 오류 HTML을 PDF로 저장하지 않음
            self.summary.permanent_failures.append(f"{rcept_no} PDF 아님")
            return self.log.log_fetch(
                pdf,
                source=SOURCE,
                request_key=request_key,
                document_key=rcept_no,
                final_outcome=Outcome.PERMANENT_FAILED,
                final_error=f"PDF 아님 ({pdf.content_type})",
            )
        path = self._save(
            rcept_no,
            "body_pdf",
            content,
            {
                "endpoint": KOFIA_DOWNLOAD_URL,
                "file_name": att.original_name,
                # 실제로 받은 곳. 폴더는 DART 접수번호 기준이고 파일은 금투협 공시 첨부다(이슈 #132)
                "origin": {
                    "source": "kofia_disclosure",
                    "matched_by": match.by,
                    "fund_code": code,
                    "companyCd": ann.company_cd,
                    "standardDt": ann.standard_dt,
                    "standardCd": ann.standard_cd,
                    "announceTtl": ann.title,
                    "serverFileNm": att.file_nm,
                },
            },
        )
        self.summary.body_matched_by[match.by] += 1
        return self.log.log_fetch(
            pdf,
            source=SOURCE,
            request_key=request_key,
            document_key=rcept_no,
            storage_path=path,
        )

    def document(self, item: dict) -> DocResult:
        rcept_no = item["rcept_no"]
        missing = [r for r in REQUIRED_ROLES if self._latest(rcept_no, r) is None]
        if not missing:
            return DocResult(skipped=True)

        doc = DocResult()
        outcomes: dict[str, Outcome] = {}
        # 표지 XML을 먼저 받는다. 본문을 찾을 펀드코드가 여기에 있다
        if "cover_xml" in missing:
            outcomes["cover_xml"] = self.cover_xml(rcept_no)
        # 표지가 일시 실패면 본문은 다음 실행으로 미룬다. 지금 이름으로 고르면
        # 다음 실행에서 표지를 받아도 그 본문을 펀드코드로 다시 확인하지 않는다
        cover = outcomes.get("cover_xml")
        if "body_pdf" in missing and cover not in (
            Outcome.RETRYABLE_FAILED,
            *STOP_OUTCOMES,
        ):
            outcomes["body_pdf"] = self.body_pdf(item)
            doc.new_pdf = outcomes["body_pdf"] is Outcome.SUCCESS

        for outcome in outcomes.values():
            if outcome in STOP_OUTCOMES:
                doc.stop = outcome
            # 영구 실패(014, 금투협 공시 없음, PDF 아님)는 그날 완료를 막지 않음.
            # 금투협 공시 없음은 룩백으로 그날을 다시 처리할 때 다시 찾는다
            if outcome in (Outcome.RETRYABLE_FAILED, *STOP_OUTCOMES):
                doc.complete = False
        doc.new_any = any(o is Outcome.SUCCESS for o in outcomes.values())
        return doc

    # ---- 하루·전체 ----

    def day(self, day: date, previous_mark: date | None) -> tuple[bool, bool]:
        """(그날 완료 여부, 실행을 멈춰야 하는지)."""
        items, outcome = self.list_stream(day)
        if outcome is not Outcome.SUCCESS:
            # 목록을 못 받은 날은 미완료. 실행을 FAILED로 끝내도록 기록(워터마크는 그날 앞에서 멈춤)
            self.summary.list_failures.append(f"{day.isoformat()} {outcome}")
            return False, outcome in STOP_OUTCOMES
        complete = True
        for item in items:
            kind, _ = classify_report(item.get("report_nm", ""))
            self.summary.kinds[kind.value] += 1
            if kind not in TARGET_KINDS:  # 신고서·대상 아님은 건수만
                continue
            if self.summary.body_pdf_new >= self.max_pdf:
                self.summary.stopped_by = f"max_pdf {self.max_pdf}"
                return False, True
            doc = self.document(item)
            if doc.skipped:
                self.summary.documents_skipped += 1
                continue
            self.summary.documents_new += int(doc.new_any)
            self.summary.body_pdf_new += int(doc.new_pdf)
            if doc.new_any and previous_mark and day <= previous_mark:
                self.summary.lookback_new.append(item["rcept_no"])
            if doc.stop:
                self.summary.stopped_by = str(doc.stop)
                return False, True
            complete = complete and doc.complete
        return complete, False

    def run(self, start: date, end: date, mark: Watermark) -> bool:
        previous_mark = mark.load()
        # 금투협 목록 없이 진행하면 모든 문서가 「공시 없음」 영구 실패가 되어 워터마크가 잘못 전진한다.
        # 목록을 못 받으면 문서를 처리하지 않고 실패로 끝낸다
        window = timedelta(days=MATCH_DAYS)
        kofia = self.kofia.load(start - window, end + window)
        if kofia is not Outcome.SUCCESS:
            self.summary.list_failures.append(f"kofia {kofia}")
            self.summary.stopped_by = f"kofia {kofia}"
            return False
        advancing = True
        current = start
        while current <= end:
            complete, stop = self.day(current, previous_mark)
            print(
                f"{current} 완료={complete} 본문PDF 신규 누적={self.summary.body_pdf_new}",
                file=sys.stderr,
            )
            if complete:
                self.summary.days_done.append(current.isoformat())
            advancing = advancing and complete
            if advancing:
                mark.advance(current, self.log.run_id, first_day=start)
            if stop:
                break
            current += timedelta(days=1)
        stopped = self.summary.stopped_by in {str(o) for o in STOP_OUTCOMES}
        return not stopped and not self.summary.list_failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DART 펀드공시 크롤러")
    parser.add_argument(
        "--from",
        dest="start",
        type=date.fromisoformat,
        help="시작 접수일. 워터마크가 있으면 생략(워터마크 − 룩백)",
    )
    parser.add_argument(
        "--to",
        dest="end",
        type=date.fromisoformat,
        help="끝 접수일. 기본은 어제(한국 시각, 오늘 목록은 아직 늘어나는 중)",
    )
    parser.add_argument("--max-pdf", type=int, default=500)
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=3,
        help="잠정값 3일(docs/storage-and-failure-rules.md 「미결」)",
    )
    parser.add_argument("--min-interval", type=float, default=1.0)
    args = parser.parse_args(argv)

    raw_root = os.environ.get("RAW_ROOT", "").strip()
    api_key = os.environ.get("OPENDART_API_KEY", "").strip()
    if not raw_root or not api_key:
        parser.error(
            ".env에 RAW_ROOT와 OPENDART_API_KEY가 필요합니다 (--env-file .env)"
        )

    mark = Watermark(raw_root, SOURCE)
    # 워터마크가 있으면 워터마크 − 룩백부터. --from은 첫 실행에만 쓰임
    start = mark.start_date(args.lookback_days) or args.start
    if start is None:
        parser.error("첫 실행에는 --from이 필요합니다")
    end = args.end or datetime.now(KST).date() - timedelta(days=1)

    config = {
        "crawler": CRAWLER_VERSION,
        "source": SOURCE,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "max_pdf": args.max_pdf,
        "lookback_days": args.lookback_days,
        "lookback_days_status": "잠정",
        "min_interval": args.min_interval,
        "user_agent": USER_AGENT,
    }
    log = RunLog(raw_root, baseline_date=end.isoformat(), config=config)
    print(f"run_id={log.run_id} {start}~{end}", file=sys.stderr)
    store = RawStore(raw_root)
    with (
        HttpClient(USER_AGENT, min_interval=args.min_interval) as client,
        HttpClient(
            USER_AGENT, min_interval=args.min_interval, verify=ssl_context()
        ) as kofia_client,
    ):
        kofia = KofiaClient(kofia_client, store, log)
        crawler = DartCrawler(client, store, log, api_key, args.max_pdf, kofia)
        try:
            ok = crawler.run(start, end, mark)
        except BaseException:
            log.finish("FAILED", {"stopped_by": "exception"})
            raise
    summary = crawler.summary
    log.finish(
        "SUCCEEDED" if ok else "FAILED",
        {
            "days_done": summary.days_done,
            "kinds": dict(summary.kinds),
            "documents_new": summary.documents_new,
            "documents_skipped": summary.documents_skipped,
            "body_pdf_new": summary.body_pdf_new,
            "cover_xml_014": summary.cover_xml_014,
            "body_matched_by": dict(summary.body_matched_by),
            "body_not_found": summary.body_not_found,
            "permanent_failures": summary.permanent_failures,
            "list_failures": summary.list_failures,
            "lookback_new": summary.lookback_new,
            "watermark": str(mark.load()),
            "stopped_by": summary.stopped_by,
        },
    )
    print(json.dumps(log.run["summary"], ensure_ascii=False, indent=1), file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
