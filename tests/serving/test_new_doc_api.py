"""새 투자설명서 채점 서버(이슈 #147). 채점 프로세스는 짧은 파이썬 명령으로 바꾼다."""

import json
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from signal_pipeline.scoring.new_doc import EXIT_TOO_MANY_PAGES, STEPS
from signal_pipeline.serving import new_doc_api as S

PASSWORD = "test-password-1234"
AUTH = {"Authorization": f"Bearer {PASSWORD}"}
PDF = b"%PDF-1.7 test"
REAL_POPEN = subprocess.Popen
OK = """
for s in {steps}: print(s, file=sys.stderr, flush=True)
json.dump({{"llm": {{"cost_usd": {cost}}}, "argv": sys.argv[1:]}}, open(out, "w"))
"""


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """serve(채점 대신 실행할 코드, 하루 상한) → TestClient. 실행한 명령은 serve.commands에 남는다."""
    commands = []

    def start(code=None, daily_usd=0.0):
        code = code or OK.format(steps=list(STEPS.values()), cost=0.02)

        def popen(command, **kwargs):
            commands.append((command, kwargs["env"]))
            script = f"import json, sys, time\nout = sys.argv[sys.argv.index('--out') + 1]\n{code}"
            return REAL_POPEN([sys.executable, "-c", script, *command[3:]], **kwargs)

        monkeypatch.setattr(S.subprocess, "Popen", popen)
        settings = S.Settings(
            PASSWORD, tmp_path / "t", tmp_path / "k", tmp_path / "state", daily_usd
        )
        return TestClient(S.create_app(settings))

    start.commands = commands
    return start


def _submit(client, body=PDF, **params):
    return client.post("/api/documents", content=body, headers=AUTH, params=params)


def _wait(client, job_id):
    for _ in range(200):
        got = client.get(f"/api/documents/{job_id}", headers=AUTH).json()
        if got["status"] != S.RUNNING:
            return got
        time.sleep(0.05)
    raise AssertionError("채점이 끝나지 않음")


def _spent(tmp_path):
    return sum(json.loads((tmp_path / "state/daily_cost.json").read_text()).values())


def test_result_and_last_step(serve):
    client = serve()
    sent = _submit(client, report_name="--out=/tmp/x", risk_grade=3)
    assert sent.status_code == 202
    got = _wait(client, sent.json()["id"])
    assert (got["status"], got["step"], got["error"]) == (S.DONE, "FINISH", None)
    ((command, env),) = serve.commands
    assert "--report-name=--out=/tmp/x" in command  # 값이 다른 인자로 읽히지 않음
    assert "--with-llm" not in command
    assert S.PASSWORD_ENV not in env


def test_uploaded_pdf_is_deleted(serve):
    client = serve()
    _wait(client, _submit(client).json()["id"])
    ((command, _),) = serve.commands
    assert not S.Path(command[3]).parent.exists()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer 틀림".encode()}])
def test_password_required(serve, headers):
    client = serve()
    sent = client.post("/api/documents", content=PDF, headers=headers)
    assert sent.status_code == 401
    assert client.get("/api/documents/x", headers=headers).status_code == 401
    assert client.get("/api/health").status_code == 200
    assert serve.commands == []


def test_bad_files_refused_before_scoring(serve, monkeypatch):
    monkeypatch.setattr(S, "MAX_BYTES", 100)
    client = serve()
    assert _submit(client, b"hello").json()["detail"]["code"] == "NOT_PDF"
    big = _submit(client, PDF + b"0" * 100)
    assert (big.status_code, big.json()["detail"]["code"]) == (413, "TOO_LARGE")
    assert serve.commands == []


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (f"sys.exit({EXIT_TOO_MANY_PAGES})", "TOO_MANY_PAGES"),
        ("sys.exit(2)", "SCORING_FAILED"),
        ("pass", "SCORING_FAILED"),
        ("time.sleep(30)", "TIMEOUT"),
        ("open(out, 'w').write('{')", "SCORING_FAILED"),
    ],
)
def test_failure_is_reported_and_next_document_is_accepted(
    serve, monkeypatch, code, error
):
    monkeypatch.setattr(S, "TIMEOUT", 1.0)
    client = serve(code)
    got = _wait(client, _submit(client).json()["id"])
    assert (got["status"], got["error"]["code"]) == (S.FAILED, error)
    assert _submit(client).status_code == 202


def test_second_document_refused_while_scoring(serve, monkeypatch):
    monkeypatch.setattr(S, "TIMEOUT", 1.0)
    client = serve("time.sleep(30)")
    first = _submit(client).json()["id"]
    second = _submit(client)
    assert (second.status_code, second.json()["detail"]["code"]) == (429, "BUSY")
    _wait(client, first)


def test_daily_limit_survives_restart(serve, tmp_path):
    client = serve(daily_usd=0.08)
    _wait(client, _submit(client).json()["id"])
    assert "--with-llm" in serve.commands[0][0]
    assert _spent(tmp_path) == pytest.approx(0.02)  # 실제 비용으로 바뀜
    client = serve(daily_usd=0.06)  # 다시 시작. 0.02 + 0.05 > 0.06
    refused = _submit(client)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (
        429,
        "DAILY_LIMIT",
    )
    assert _submit(client).json()["detail"]["code"] == "DAILY_LIMIT"  # BUSY로 남지 않음


def test_crashed_scoring_keeps_reserved_cost(serve, tmp_path):
    client = serve("sys.exit(9)", daily_usd=1.0)
    _wait(client, _submit(client).json()["id"])
    assert _spent(tmp_path) == pytest.approx(S.DOCUMENT_USD)


def test_unknown_id(serve):
    got = serve().get("/api/documents/none", headers=AUTH)
    assert (got.status_code, got.json()["detail"]["code"]) == (404, "NOT_FOUND")


def test_settings_are_checked_before_serving(tmp_path):
    with pytest.raises(ValueError, match=S.PASSWORD_ENV):
        S.load_settings({})
    env = {
        S.PASSWORD_ENV: PASSWORD,
        "SIGNAL_API_TERMS": __file__,
        "SIGNAL_API_KIWI_DICT": __file__,
        "SIGNAL_API_STATE_DIR": str(tmp_path),
        "SIGNAL_API_DAILY_USD": "0",
    }
    with pytest.raises(ValueError, match="sha256"):
        S.load_settings(env)
    with pytest.raises(ValueError, match="자 이상"):
        S.load_settings(env | {S.PASSWORD_ENV: "short"})
    with pytest.raises(ValueError, match=S.TOKEN_ENV):
        S.load_settings(env | {"SIGNAL_API_DAILY_USD": "1"})


def test_killed_scoring_leaves_no_pdf_copy(serve, monkeypatch, tmp_path):
    """시간 초과로 강제 종료된 채점 프로세스의 임시 폴더도 접수 폴더와 함께 지워진다."""
    monkeypatch.setattr(S, "TIMEOUT", 2.0)
    note = tmp_path / "note"
    client = serve(
        "import tempfile\n"
        "d = tempfile.mkdtemp(); open(d + '/copy.pdf', 'w').write('x')\n"
        f"open({str(note)!r}, 'w').write(d); time.sleep(30)"
    )
    got = _wait(client, _submit(client).json()["id"])
    assert got["error"]["code"] == "TIMEOUT"
    assert not S.Path(note.read_text()).exists()


def test_undecodable_stderr_does_not_disable_timeout(serve, monkeypatch):
    monkeypatch.setattr(S, "TIMEOUT", 2.0)
    client = serve(
        "sys.stderr.buffer.write(b'\\xff\\n'); sys.stderr.flush(); time.sleep(30)"
    )
    got = _wait(client, _submit(client).json()["id"])
    assert got["error"]["code"] == "TIMEOUT"


def test_bad_report_name_costs_nothing(serve, tmp_path):
    client = serve(daily_usd=1.0)
    assert _submit(client, report_name="a\x00").status_code == 422
    assert serve.commands == []
    assert not (tmp_path / "state/daily_cost.json").exists()


def test_busy_is_answered_before_reading_the_file(serve, monkeypatch):
    monkeypatch.setattr(S, "TIMEOUT", 2.0)
    client = serve("time.sleep(30)")
    first = _submit(client).json()["id"]
    assert _submit(client, b"not a pdf").json()["detail"]["code"] == "BUSY"
    _wait(client, first)


def test_password_must_fit_in_a_header(tmp_path):
    env = {
        S.PASSWORD_ENV: "비밀번호는한글로열두자이상",
        "SIGNAL_API_TERMS": "t",
        "SIGNAL_API_KIWI_DICT": "k",
        "SIGNAL_API_STATE_DIR": str(tmp_path),
        "SIGNAL_API_DAILY_USD": "0",
    }
    with pytest.raises(ValueError, match="영문"):
        S.load_settings(env)


def test_bedrock_key_is_passed_only_when_used(serve, monkeypatch):
    monkeypatch.setenv(S.TOKEN_ENV, "fake")
    for usd in (0.0, 1.0):
        client = serve(daily_usd=usd)
        _wait(client, _submit(client).json()["id"])
    assert [S.TOKEN_ENV in env for _, env in serve.commands] == [False, True]


@pytest.mark.parametrize(
    ("today", "accepted"),
    [
        ("2027-01-17", False),
        ("2027-01-18", True),
        ("2027-01-23", True),
        ("2027-01-24", False),
    ],
)
def test_no_daily_limit_only_in_given_days(tmp_path, monkeypatch, today, accepted):
    class Clock(S.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(f"{today}T12:00:00+09:00")

    monkeypatch.setattr(S, "datetime", Clock)
    days = S.parse_days("2027-01-18/2027-01-23")
    budget = S.DailyBudget(tmp_path, S.DOCUMENT_USD, days)
    assert budget.reserve() == today
    assert (budget.reserve() == today) is accepted
    spent = json.loads((tmp_path / "daily_cost.json").read_text())
    assert spent[today] == pytest.approx(S.DOCUMENT_USD * (2 if accepted else 1))


@pytest.mark.parametrize("text", ["2027-01-18", "2027-01-23/2027-01-18", "1/18~1/23"])
def test_bad_no_limit_days_stop_the_server(text):
    with pytest.raises(ValueError):
        S.parse_days(text)
