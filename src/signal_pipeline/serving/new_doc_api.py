"""새 투자설명서를 받아 채점하는 웹 서버(연구용, 이슈 #147).

- POST /api/documents: 본문에 PDF를 그대로 담아 보낸다. 접수 번호를 바로 돌려준다(202)
- GET /api/documents/{접수 번호}: 진행 단계. 끝나면 결과(scoring.new_doc의 JSON)
- GET /api/health: 서버 상태(비밀번호 없음)
- 채점은 scoring.new_doc을 별도 프로세스로 실행한다. PDF 처리가 멈추거나 메모리를 다 써도 서버는 남는다
- 한 번에 1건만 채점한다. 접수 상태를 메모리에 두므로 서버 프로세스는 1개만 띄운다. 다시 시작하면 결과가 사라진다
- 올린 PDF와 결과 파일은 임시 폴더에 두고 채점이 끝나면 지운다

환경 변수: SIGNAL_API_PASSWORD(12자 이상), SIGNAL_API_TERMS, SIGNAL_API_KIWI_DICT, SIGNAL_API_STATE_DIR,
  SIGNAL_API_DAILY_USD(하루 LLM 비용 상한. 0이면 LLM을 부르지 않음), AWS_BEARER_TOKEN_BEDROCK(LLM을 켤 때),
  SIGNAL_API_NO_LIMIT_DAYS(선택. 하루 상한을 적용하지 않는 기간. 예: 2027-01-18/2027-01-23, 양 끝 날짜 포함)
사용: uv run python -m signal_pipeline.serving.new_doc_api [--host 127.0.0.1] [--port 8000]
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import math
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from signal_pipeline.extraction.bedrock import TOKEN_ENV
from signal_pipeline.scoring import axis12
from signal_pipeline.scoring.new_doc import EXIT_TOO_MANY_PAGES, STEPS

log = logging.getLogger(__name__)

PASSWORD_ENV = "SIGNAL_API_PASSWORD"
MIN_PASSWORD = 12
MAX_BYTES = 30 * 1024 * 1024
MAX_PAGES = 300
DOCUMENT_USD = 0.05  # 문서 1건의 LLM 비용 상한
TIMEOUT = 600.0  # 채점 1건의 제한 시간(초). LLM 4필드가 2회씩 60초를 모두 써도 들어간다
KEEP_JOBS = 20  # 메모리에 남겨 두는 접수 수
KST = ZoneInfo("Asia/Seoul")
BEARER = HTTPBearer(
    auto_error=False
)  # 형식이 틀려도 아래 MESSAGES 형식으로 답하려고 직접 확인

RUNNING, DONE, FAILED = "RUNNING", "DONE", "FAILED"
MESSAGES = {
    "UNAUTHORIZED": "비밀번호가 맞지 않습니다.",
    "NOT_PDF": "PDF 파일이 아닙니다.",
    "TOO_LARGE": f"파일이 {MAX_BYTES // 1024 // 1024}MB를 넘습니다.",
    "BUSY": "다른 문서를 채점하고 있습니다. 잠시 뒤 다시 시도해 주세요.",
    "DAILY_LIMIT": "오늘 채점할 수 있는 비용을 모두 썼습니다. 내일 다시 시도해 주세요.",
    "NOT_FOUND": "접수 기록이 없습니다. 서버가 다시 시작됐을 수 있으니 파일을 다시 올려 주세요.",
    "TOO_MANY_PAGES": f"{MAX_PAGES}쪽을 넘는 문서는 채점할 수 없습니다.",
    "TIMEOUT": "채점 시간이 초과됐습니다.",
    "SCORING_FAILED": "채점하지 못했습니다.",
}


@dataclass(frozen=True)
class Settings:
    password: str
    terms: Path
    kiwi_dict: Path
    state_dir: Path
    daily_usd: float
    no_limit_days: tuple[date, date] | None = None


@dataclass(frozen=True)
class Job:
    status: str = RUNNING
    step: str | None = None
    result: dict | None = None
    error: str | None = None


def parse_days(text: str) -> tuple[date, date]:
    """「시작일/종료일」. 형식이 다르거나 순서가 바뀌면 ValueError."""
    first, last = map(date.fromisoformat, text.split("/"))
    if first > last:
        raise ValueError(f"종료일이 시작일보다 빠름: {text}")
    return first, last


def load_settings(env: Mapping[str, str]) -> Settings:
    """설정이 빠졌거나 700선 파일이 다르면 서버를 띄우지 않는다(ValueError·OSError)."""
    names = ("TERMS", "KIWI_DICT", "STATE_DIR", "DAILY_USD")
    missing = [
        n for n in (PASSWORD_ENV, *(f"SIGNAL_API_{n}" for n in names)) if not env.get(n)
    ]
    if missing:
        raise ValueError(f"환경 변수가 필요함: {', '.join(missing)}")
    settings = Settings(
        password=env[PASSWORD_ENV],
        terms=Path(env["SIGNAL_API_TERMS"]),
        kiwi_dict=Path(env["SIGNAL_API_KIWI_DICT"]),
        state_dir=Path(env["SIGNAL_API_STATE_DIR"]),
        daily_usd=float(env["SIGNAL_API_DAILY_USD"]),
        no_limit_days=parse_days(days)
        if (days := env.get("SIGNAL_API_NO_LIMIT_DAYS"))
        else None,
    )
    if len(settings.password) < MIN_PASSWORD or not settings.password.isascii():
        raise ValueError(
            f"{PASSWORD_ENV}는 영문·숫자·기호로 {MIN_PASSWORD}자 이상이어야 함"
        )
    if not math.isfinite(settings.daily_usd) or settings.daily_usd < 0:
        raise ValueError("SIGNAL_API_DAILY_USD는 0 이상이어야 함")
    if settings.daily_usd and not env.get(TOKEN_ENV):
        raise ValueError(f"LLM을 켜려면 {TOKEN_ENV}이 필요함")
    axis12.check_sha256(settings.terms, axis12.TERMS_SHA256)
    axis12.check_sha256(settings.kiwi_dict, axis12.KIWI_DICT_SHA256)
    return settings


class DailyBudget:
    """날짜별 LLM 비용. 채점 전에 문서 상한을 먼저 더해 두고, 끝나면 실제 비용으로 바꾼다.

    파일에 남기므로 서버를 다시 시작해도 0으로 돌아가지 않는다. 채점이 비정상으로 끝나면 먼저 더한 금액이 남는다.
    """

    def __init__(
        self,
        state_dir: Path,
        limit: float,
        no_limit_days: tuple[date, date] | None = None,
    ) -> None:
        state_dir.mkdir(parents=True, exist_ok=True)
        self._path = state_dir / "daily_cost.json"
        self._limit = limit
        self._no_limit_days = no_limit_days
        self._lock = threading.Lock()
        self._read()  # 파일이 손상됐으면 서버를 띄울 때 멈춘다

    def _read(self) -> dict[str, float]:
        if not self._path.exists():
            return {}
        return json.loads(self._path.read_text(encoding="utf-8"))

    def _add(self, day: str, usd: float) -> None:
        spent = self._read()
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(spent | {day: spent.get(day, 0.0) + usd}))
        tmp.replace(self._path)

    def reserve(self) -> str | None:
        """예산을 잡은 날짜. 하루 상한을 넘으면 None."""
        today = datetime.now(KST).date()
        day = today.isoformat()
        days = self._no_limit_days
        limit = math.inf if days and days[0] <= today <= days[1] else self._limit
        with self._lock:
            if self._read().get(day, 0.0) + DOCUMENT_USD > limit + 1e-9:
                return None
            self._add(day, DOCUMENT_USD)
        return day

    def settle(self, day: str, usd: float) -> None:
        with self._lock:
            self._add(day, usd - DOCUMENT_USD)


class Scorer:
    """접수 상태와 채점 프로세스 1개."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._budget = DailyBudget(
            settings.state_dir, settings.daily_usd, settings.no_limit_days
        )
        self._slot = threading.Lock()
        self._jobs: dict[str, Job] = {}

    @property
    def busy(self) -> bool:
        return self._slot.locked()

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def start(self, folder: tempfile.TemporaryDirectory, options: list[str]) -> str:
        """folder의 document.pdf를 채점하기 시작하고 접수 번호를 돌려준다. 시작하지 못하면 사유 코드로 ValueError."""
        if not self._slot.acquire(blocking=False):
            raise ValueError("BUSY")
        try:
            day = None
            if self._settings.daily_usd:
                day = self._budget.reserve()
                if day is None:
                    raise ValueError("DAILY_LIMIT")
            job_id = uuid.uuid4().hex
            for old in list(self._jobs)[: 1 - KEEP_JOBS]:
                del self._jobs[old]
            self._jobs[job_id] = Job()
            threading.Thread(
                target=self._work, args=(job_id, folder, options, day), daemon=True
            ).start()
        except BaseException:
            self._slot.release()
            raise
        return job_id

    def _work(
        self,
        job_id: str,
        folder: tempfile.TemporaryDirectory,
        options: list[str],
        day: str | None,
    ) -> None:
        try:
            with folder as path:
                job = self._score(job_id, Path(path), options, use_llm=day is not None)
            if day and job.result:
                self._budget.settle(day, (job.result["llm"] or {}).get("cost_usd", 0.0))
        except Exception:
            log.exception("채점 작업 실패")
            job = replace(self._jobs[job_id], status=FAILED, error="SCORING_FAILED")
        finally:
            self._slot.release()
        self._jobs[job_id] = job

    def _score(
        self, job_id: str, folder: Path, options: list[str], *, use_llm: bool
    ) -> Job:
        out = folder / "result.json"
        command = [
            sys.executable, "-m", "signal_pipeline.scoring.new_doc",
            str(folder / "document.pdf"), "--out", str(out),
            "--terms", str(self._settings.terms),
            "--kiwi-dict", str(self._settings.kiwi_dict),
            "--max-pages", str(MAX_PAGES), *options,
        ]  # fmt: skip
        if use_llm:
            command += ["--with-llm", "--budget-usd", str(DOCUMENT_USD)]
        # 강제 종료돼도 PDF 사본이 남지 않게, 채점 프로세스의 임시 폴더를 접수 폴더 안에 둔다
        env = os.environ | {"TMPDIR": str(folder), "PYTHONIOENCODING": "utf-8"}
        for secret in (PASSWORD_ENV, *(() if use_llm else (TOKEN_ENV,))):
            env.pop(secret, None)
        code, timed_out = self._run(job_id, command, env)
        job = self._jobs[job_id]
        if timed_out:
            return replace(job, status=FAILED, error="TIMEOUT")
        if code == EXIT_TOO_MANY_PAGES:
            return replace(job, status=FAILED, error="TOO_MANY_PAGES")
        if code not in (0, 1) or not out.exists():
            log.error("채점 프로세스 종료 코드 %s", code)
            return replace(job, status=FAILED, error="SCORING_FAILED")
        result = json.loads(out.read_text(encoding="utf-8"))
        return replace(job, status=DONE, result=result)

    def _run(
        self, job_id: str, command: list[str], env: dict[str, str]
    ) -> tuple[int, bool]:
        """(종료 코드, 시간 초과 여부). 표준 오류에 나오는 단계 이름을 접수 상태에 옮기고 나머지는 서버 로그에 남긴다."""
        steps = {label: key for key, label in STEPS.items()}
        timed_out = threading.Event()
        with subprocess.Popen(
            command, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", env=env
        ) as process:
            _kill_first_when_out_of_memory(process.pid)

            def stop() -> None:
                timed_out.set()
                process.kill()

            timer = threading.Timer(TIMEOUT, stop)
            timer.start()
            try:
                for line in process.stderr or ():
                    if step := steps.get(line.strip()):
                        self._jobs[job_id] = replace(self._jobs[job_id], step=step)
                    else:
                        log.warning("채점: %s", line.rstrip())
                process.wait()
            finally:
                timer.cancel()
        return process.returncode, timed_out.is_set()


def _kill_first_when_out_of_memory(pid: int) -> None:
    """메모리가 모자라면 서버보다 채점 프로세스가 먼저 종료되게 한다(Linux에만 있는 설정)."""
    setting = Path(f"/proc/{pid}/oom_score_adj")
    try:
        if setting.exists():
            setting.write_text("1000")
    except OSError:  # 이미 끝난 프로세스
        log.warning("oom_score_adj를 바꾸지 못함")


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": MESSAGES[code]})


async def _save_pdf(request: Request, path: Path) -> None:
    """요청 본문을 나눠 받아 저장한다. 크기를 넘거나 PDF가 아니면 받기를 멈춘다."""
    size = 0
    with path.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BYTES:
                raise _error(413, "TOO_LARGE")
            f.write(chunk)
    with path.open("rb") as f:
        if b"%PDF-" not in f.read(1024):
            raise _error(415, "NOT_PDF")


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    scorer = Scorer(settings)

    def check_password(
        given: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
    ) -> None:
        password = given.credentials if given else ""
        if not hmac.compare_digest(password.encode(), settings.password.encode()):
            raise _error(401, "UNAUTHORIZED")

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/api/documents", status_code=202, dependencies=[Depends(check_password)])
    async def submit(
        request: Request,
        report_name: Annotated[
            str | None, Query(max_length=300, pattern=r"^[^\x00]*$")
        ] = None,
        etf: Literal["auto", "yes", "no"] = "auto",
        risk_grade: Annotated[int | None, Query(ge=1, le=6)] = None,
        corp_code: Annotated[str | None, Query(pattern=r"^[0-9]{8}$")] = None,
    ) -> dict:
        if scorer.busy:  # 큰 파일을 받기 전에 먼저 답한다
            raise _error(429, "BUSY")
        given = {
            "report-name": report_name,
            "etf": etf,
            "risk-grade": risk_grade,
            "corp-code": corp_code,
        }
        options = [f"--{k}={v}" for k, v in given.items() if v is not None]
        folder = tempfile.TemporaryDirectory(prefix="new-doc-api-")
        try:
            await _save_pdf(request, Path(folder.name) / "document.pdf")
            return {"id": scorer.start(folder, options), "steps": STEPS}
        except ValueError as error:
            folder.cleanup()
            raise _error(429, str(error)) from error
        except BaseException:
            folder.cleanup()
            raise

    @app.get("/api/documents/{job_id}", dependencies=[Depends(check_password)])
    def status(job_id: str) -> dict:
        job = scorer.get(job_id)
        if job is None:
            raise _error(404, "NOT_FOUND")
        error = job.error and {"code": job.error, "message": MESSAGES[job.error]}
        return {
            "id": job_id,
            "status": job.status,
            "step": job.step,
            "error": error,
            "result": job.result,
        }

    return app


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        app = create_app(load_settings(os.environ))
    except (OSError, ValueError) as error:
        print(f"설정 오류: {error}", file=sys.stderr)
        return 2
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
