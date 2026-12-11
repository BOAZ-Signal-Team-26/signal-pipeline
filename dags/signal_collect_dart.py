"""DART 수집만 매일 한 번 실행하는 최소 DAG.

설계의 운영 DAG `signal_extract`(docs/architecture.md 3-1)가 아니다. 수집 작업 하나만 있고 추출·적재·실행 마감은 없다.

- 수집분은 EC2 로컬 디스크(`LOCAL_RAW_ROOT`)에만 쌓인다. S3와 RDS에는 쓰지 않는다.
  수집기가 `RAW_ROOT`를 로컬 경로로만 다루기 때문이다(architecture.md 3-3의 S3 전환 전).
  EC2 환경 파일의 `RAW_ROOT`(S3 주소)는 이 작업에서만 로컬 경로로 바꾼다
- 인증키는 작업이 SSM Parameter Store에서 읽어 수집기 프로세스의 환경 변수로만 넘긴다(architecture.md 4-2)
- 첫 실행은 `FIRST_FROM`부터 받고, 그 뒤 실행은 수집기가 워터마크 − 룩백부터 받는다(`--from`은 첫 실행에만 쓰임).
  실행 한 번에 새로 받는 본문 PDF는 수집기 기본 상한(500건)까지이고, 상한에 닿아도 성공으로 끝나 다음 실행이 이어 받는다
- 시작일을 배포일보다 앞에 둔다. catchup을 끄면 Airflow는 가장 최근 구간 하나만 실행하므로, 일시 중지를 푼 직후 한 번 실행된다

작업 방식은 architecture.md 2-3을 따른다: BashOperator로 `uv run python -m signal_pipeline.<모듈>`,
공유 pool `signal_cpu`, `max_active_runs=1`.
"""

import shlex
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow import DAG
from airflow.operators.bash import BashOperator

# 이 파일은 signal-pipeline 저장소의 dags/ 아래에 있다. EC2에서는 /opt/signal/signal-pipeline
PIPELINE_DIR = Path(__file__).resolve().parents[1]
LOCAL_RAW_ROOT = "/var/lib/signal/data"
FIRST_FROM = "2026-09-30"
SSM_GET = "/opt/signal/bin/ssm-get"

with DAG(
    dag_id="signal_collect_dart",
    start_date=pendulum.datetime(2026, 12, 10, tz="Asia/Seoul"),
    schedule="0 6 * * *",
    catchup=False,
    max_active_runs=1,
    tags=["collect"],
) as dag:
    BashOperator(
        task_id="collect_dart",
        # 대입과 export를 나눈다. 한 줄로 쓰면 SSM 읽기가 실패해도 다음 명령이 실행된다
        bash_command=(
            "set -euo pipefail\n"
            f"cd {shlex.quote(str(PIPELINE_DIR))}\n"
            f'OPENDART_API_KEY="$({SSM_GET} /signal/dart/api_key)"\n'
            "export OPENDART_API_KEY\n"
            f"uv run python -m signal_pipeline.collectors.dart --from {FIRST_FROM}\n"
        ),
        env={"RAW_ROOT": LOCAL_RAW_ROOT},
        append_env=True,
        pool="signal_cpu",
        execution_timeout=timedelta(hours=4),
    )
