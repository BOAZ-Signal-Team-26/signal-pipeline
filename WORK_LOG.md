# 작업 기록

## 2026-12-27 — 새 투자설명서를 받아 채점하는 웹 서버(이슈 #147)

- 바꾼 것
  - `serving/new_doc_api.py` 신설: PDF 접수, 진행 단계와 결과 조회. 채점은 별도 프로세스에서 한 번에 1건. 비밀번호, 파일 30MB·300쪽, 문서당 0.05달러, 하루 비용 상한
  - `scoring/new_doc.py`: 쪽수 상한(`--max-pages`)과 종료 코드 3 추가
  - `pyproject.toml`: 서버용 의존성 묶음 `api`(FastAPI, uvicorn) 추가
- 바꾸지 않은 것
  - 채점 규칙과 결과 형식. AWS 서버와 배포, 웹 화면은 만들지 않음. 결과를 DB·S3에 저장하지 않음
- 검증: 로컬 서버에 원본 PDF 3건을 올려 명령행 `new_doc`과 결과가 같음을 확인(LLM 제외). 손상된 PDF와 채점 중 추가 요청도 확인함

## 2026-12-27 — 새 투자설명서 1건의 설명의무·읽기 난이도 결과를 한 번에 내는 연결 코드(이슈 #145)

- 바꾼 것
  - `scoring/new_doc.py` 신설: PDF를 한 번만 추출해 축 4와 축 1·2를 채점하고 JSON 하나로 냄. 한쪽이 실패해도 다른 쪽 결과를 내고, 진행 단계를 알림
  - `scoring/axis12_new.py` 신설: 지표 3개의 기준 문서 안 위치, 절별 문장 길이, 고칠 위치(100어절 초과 문장, 설명을 찾지 못한 용어)
  - `scoring/axis12_reference.py`와 기준 파일 신설: 기준 문서 485건(prep-9)의 분자·분모. 700선 파일, Kiwi, 파서 버전이 다르면 멈춤
  - `scoring/axis4_new.py`: 추출과 채점을 나눔. 판정을 점검표 출처 절로 묶고 묶음마다 상태별 개수를 냄. LLM 단계의 결과(`llm.state`)와 비용 상한 중단 사유(`LLM_BUDGET_STOPPED`)를 구분함
  - `scoring/axis12.py`: 본문에서 뺄 구간을 돌려주는 `body_regions`를 분리함
  - `docs/scoring-and-population.md`: 결과 필드와 규칙 기재
- 바꾸지 않은 것
  - 축 4 판정 규칙, 축 1·2 계산 규칙, v0 결과와 점수, 대시보드
  - 웹 화면, AWS 서버, 쉬운 문장 변환은 만들지 않음. 두 결과를 합산하지 않음
- 검증: 원본 PDF 6건을 처음부터 끝까지 실행해 기존 `axis4_new` 판정과 같음을 확인. 기준 파일은 검토한 시제품과 지표 3개 485건, 절 묶음 35개가 모두 같음. 실제 LLM 호출 1건(12월 27일, 접수번호 20260910000219): 4회 호출이 모두 성공해 10항목이 모두 판정됨(있음 9, 없음 1). 비용 0.025달러, 전체 36초. 그 밖의 LLM 시험은 가짜 응답을 씀

## 2026-12-27 — LLM 비용만 쓰고 결과를 받지 못하는 실행을 호출 전에 거부(이슈 #140)

- 바꾼 것
  - `scoring/axis4_new.py`: `--out` 파일이 이미 있으면 채점 전에 종료 코드 2로 끝냄
  - `scoring/axis4_llm.py` `check_raw_dir`: `--save-raw`가 새 폴더나 빈 폴더가 아니면 LLM 호출 전에 거부. `axis4_new`와 `axis4_replay fresh`가 함께 씀
  - `scoring/axis4_replay.py` `fresh`: `--sample`이 1보다 작으면 LLM 호출 전에 거부. 0이면 한 건도 대조하지 않고 성공으로 끝나고, 음수면 의도하지 않은 문서 수를 호출하던 문제
  - `tests/scoring/`: 위 경우에 채점이나 LLM 호출 준비로 넘어가지 않는지 확인하는 테스트 추가
- 바꾸지 않은 것
  - 판정 규칙, 공식 결과, 기존 파일을 덮어쓰지 않는 마지막 검사(`write_new`)
- 검증: 수정 전 실패와 수정 후 통과 확인. LLM은 호출하지 않음

## 2026-12-26 — 표본 대조 중 PDF 재추출 실패로 전체가 멈추는 오류 수정(이슈 #140)

- 바꾼 것
  - `scoring/axis4_new.py` `score_pdf`: LLM을 부르지 않은 결과에도 필드별 요약(`fields`)을 빈 값으로 넣음. 추출에 실패한 문서에서 `axis4_replay fresh`가 `KeyError`로 멈추고, 앞서 끝낸 문서의 대조 결과를 잃던 원인
  - `scoring/axis4_replay.py` `fresh`: 불일치 기록에 문서의 추출 상태와 실패 사유(`extraction`)를 남김
  - `tests/scoring/test_axis4_replay.py`: 둘째 PDF 추출이 실패해도 두 문서의 결과와 비용이 남는지 확인하는 테스트 추가
- 바꾸지 않은 것
  - 판정 규칙과 기존 50건 대조 결과(두 번 모두 끝까지 실행됨). 추출에 실패한 문서의 10항목은 「판정 불가」로 대조 분모에 들어감
- 검증: 실제 PDF 2건 중 1건을 손상시켜 수정 전 오류와 수정 후 완료를 확인(LLM 호출은 가짜로 대체). pytest 통과, DB가 필요한 테스트는 로컬에서 건너뜀

## 2026-12-26 — 축 1·2 원지표 계산 코드를 노트북에서 저장소로 옮김(이슈 #143)

- 바꾼 것
  - `src/signal_pipeline/scoring/axis12.py` 신설: 평균 문장 길이, 2-1 전문용어 밀도, 2-2 설명 안 한 비율 계산. 규칙은 데이터 사이언스(다빈)의 11월 25일 노트북과 같음. 같은 모듈의 명령으로 `signal-data`의 prep-8 추출 결과를 다시 계산해 v0 CSV와 칼럼별로 대조함
  - 새 문서 검사(`check_new_document`): 문장·명사·700선 단어가 0개이거나, 제1부·제2부를 찾지 못했거나, 본문이 많이 빠진 문서를 판정 불가로 바꿈. v0 대조에는 적용하지 않음. 본문 누락 기준 10%와 부를 찾지 못한 경우의 판정 불가 처리를 확정(12월 26일 PM 결정)
  - `pyproject.toml`, `uv.lock`: `kiwipiepy` 0.24.1, `kiwipiepy_model` 0.24.0 고정
  - `docs/scoring-and-population.md` 「축 1·2 원지표 계산 규칙」: 노트북에만 있던 규칙과 알려진 한계 기재
- 바꾸지 않은 것
  - v0 결과 CSV, 파트 B 점수, 대시보드 게시본
  - 계산 방식의 한계(쪽을 넘는 문장, 긴 문장으로 섞인 표)
  - 700선 파일 2개는 공개 저장소라 넣지 않음. 단어목록 CSV는 Notion에서 받은 사본이고 원본과 같은지는 데이터 사이언스(다빈) 확인 전
- 검증: v0 504건 대조에서 접수번호·보고서명을 뺀 칼럼 27개 모두 불일치 0건(비율 최대 차이 3.6e-15). 추출 결과 501개 중 새 문서 검사에서 판정 불가가 나온 것은 3개(본문 누락 1개, 부·절이 없는 간이투자설명서 2개). `ruff check`, `ruff format --check`, `pytest` 통과

## 2026-12-26 — 완료 판정 체크리스트 판정 초안과 새 문서 채점 화면 결정 반영(이슈 #127)

- 바꾼 것
  - `docs/acceptance-checklist.md`: 「12월 23일 판정」 칸 18개 기입(통과 16, 대체 통과 1, 대기 1). 5-2 확인 명령에 대상 기간(12월 17일~23일)을 넣음
  - `docs/io-schema.md`: `fix_locations`·`drafting_standard_check`가 동결 때 미구현이었고 예비 기간에 만든다는 결정(12월 26일 PM 결정)
  - `docs/dashboard-design.md`: 새 투자설명서 채점 화면을 별도 웹 화면으로 만든다는 결정(12월 26일 PM 결정)
- 바꾸지 않은 것
  - 인수 서명 4칸, 3-2(분석·리서치(민석) 검토 대기), 공식 결과와 대시보드 게시본
- 검증: 공개 주소 3화면 열람, 1-2 대조 명령, 대시보드 테스트, DDL 대조 실행. `git diff --check` 통과. 코드 변경 없음

## 2026-12-26 — 축 1·2 v0의 표준문안 미제외를 한계로 기재(이슈 #127)

- 바꾼 것
  - `docs/scoring-and-population.md` 전처리 규칙: v0은 표준문안(모든 상품에 같은 문구)을 빼지 않고 계산했고, v0 분포와 비교하는 새 문서도 빼지 않는다고 적음. 자산 버전 기록의 표준문안 목록은 표준문안을 빼는 버전에서만 기록하도록 고침
  - `docs/pipeline-quality-report.md` 4절: 「축 1·2 표준문안 미제외」 행 추가. 축 1 순위 변화 근사 계산 결과 포함
- 바꾸지 않은 것
  - 축 1·2 v0 결과, 파트 B 점수, 대시보드 게시본. 504건은 다시 계산하지 않음
- 검증: `git diff --check` 통과. 코드 변경 없음

## 2026-12-12 — 대시보드 사용자 ListBucket 서술을 signal-infra PR #53에 맞춤(이슈 #138)

- 바꾼 것
  - `docs/dashboard-design.md` 「AWS 구축 후(S3 전환)」, `dashboard/README.md` 배포 절차 2번: 대시보드 전용 IAM 사용자 권한을 `exports/*`의 `s3:GetObject`만으로 고침. signal-infra PR #53과 실제 계정 정책(12월 12일 확인)이 `s3:ListBucket`을 주지 않음
  - 영향을 적음: `official.json`에 적힌 선택 파일이 S3에 없으면 `NoSuchKey(404)`가 아니라 `AccessDenied(403)`로 오류가 남. 경로가 비어 있는 선택 파일은 읽지 않으므로 영향 없음
- 바꾸지 않은 것
  - `dashboard/data_loader.py`: `NoSuchKey`만 없는 파일로 보고 나머지 오류는 그대로 올리는 동작을 유지. 권한 오류를 숨기지 않기 위함
- 검증: `git diff --check` 통과. 코드 변경 없음

## 2026-12-12 — EC2 수집 경로 본문 확보율 한계 기재

- 바꾼 것
  - `docs/pipeline-quality-report.md` 4절: 「EC2 수집 경로의 본문 PDF 확보율」 행 추가(1,346건 중 346건 미확보, 원인 3종). 미확보 문서는 수집 대상에서 빼지 않고 영구 실패로 남김(12월 12일 PM 결정). 무인 실행 행에 2회 산정 기준·EC2 로컬 디스크 저장·실행당 500건 기재(PR #131 크로스체크 요청 반영)
- 바꾸지 않은 것
  - 수집기 코드(연결 규칙 보완은 12월 16일 동결 뒤)

## 2026-12-12 — 재검증 체크리스트 초안, 품질 리포트·아키텍처·스키마 문서 정리

- 바꾼 것
  - `docs/acceptance-checklist.md` 신설: 12월 23일 완료 판정용 체크리스트. 산출물 4종 완료 조건을 18개 항목으로 나누고 확인 방법·사전 점검 결과(통과 12, 대체 통과 1, 미통과 1, 대기 2, 동결 뒤 확인 2)·인수 서명 칸을 둠. 대시보드-잔차 대조 명령 포함(12월 12일 실행: 489행 불일치 0건). `db/verify_schema_ddl.py` 12월 12일 실행 불일치 0건
  - `docs/pipeline-quality-report.md`: 2-1절에 PR #133 수집 경로 변경과 영향 없음 기재, 2-7절 대시보드 행 갱신, 2-8절(부·절별 판정 요약, 쉬운 문장 파일럿) 신설, 3절 테스트 수치 427개·대시보드 12개, 4절 기준일 12월 12일
  - `docs/architecture.md`: 금투협 서술에 본문 PDF 수집 경로 변경 덧붙임, 대시보드 행 갱신
  - `docs/data-model.md`: decimal 정밀도를 지정하지 않기로 함(12월 12일 PM 결정, 6개 칼럼이 모두 점수·비율). 운영 DB 제품·버전은 RDS PostgreSQL 16.15로 이미 기록돼 있어 「그 밖의 스키마 미결」에서 해당 행을 지움
  - `docs/README.md` 목록에 체크리스트 추가
- 바꾸지 않은 것
  - `docs/schema.dbml`의 decimal 주석(「precision 미정」): 설명 문구라 DDL 대조에 영향이 없고, 동결 전 DBML 수정을 피함
  - `docs/data-model.md`의 다른 미결 행(9월 30일 기한 항목 등)

## 2026-12-12 — 대시보드 부·절별 판정 요약과 쉬운 문장 변환 게시(이슈 #134·#136)

- 바꾼 것
  - PR #135: 화면 2 구역 A에 축 4 부·절별 판정 요약과 감점 사유 표 추가, 구역 B 절별 점수 대기 안내 삭제(12월 12일 PM 결정: 완료 조건 「부·절별 점수와 감점 사유」를 축 4 판정으로 대신)
  - PR #137: `build_exports.py --rewrite-jsonl`로 의미 보존 검사 통과 변환문만 `section_scores.parquet`에 게시, 화면 3은 원문·변환문만 표시
  - 쉬운 문장 파일럿(Nova 2 Lite, 문서 2건 × 제2부 10절·13절 = 4건): 비용 0.006달러, 표시 허용 3건, 의미 보존 검사 차단 1건, 호출 실패 0건. `exports/rewrite/rewrite_pilot__20261212.jsonl`
  - 게시본 `exports/runs/score-20261210T130234Z-ff1b__pub-20261212T142818-44aaae97/`를 S3에 새 키로 올리고 `exports/official.json` 교체. S3 읽기 확인(대표 489건, 변환문 3건)
- 바꾸지 않은 것
  - 축 4 판정·잔차·파트 B 결과(12월 10일 게시본과 같음)
  - 두 PR은 리뷰 없이 관리자 권한으로 병합(PM 지시, 사후 리뷰 요청 안 함)

## 2026-12-12 — 최소 DAG EC2 반영 확인과 품질 리포트·아키텍처 문서 갱신

- 바꾼 것
  - EC2 Airflow 확인(읽기만): `signal_collect_dart` 등록·일시 중지 해제, 12월 12일 06시 스케줄 실행 성공(23분)
  - `docs/pipeline-quality-report.md` 2-7절 Airflow 행, 4절 무인 실행 행, 상태 줄. 무인 실행 방식이 최소 DAG로 정해져(PR #131) 미결 절을 지움
  - `docs/architecture.md` 「구축 상태」의 운영 DAG·최소 DAG 행
- 바꾸지 않은 것
  - 실행 기록 표: 12월 13일 두 번째 실행 결과가 나온 뒤 넣음

## 2026-12-11 — DART 수집만 실행하는 최소 DAG 추가(이슈 #130)

- 바꾼 것
  - `dags/signal_collect_dart.py` 추가: DART 수집기를 매일 06시(한국 시각)에 실행하는 작업 하나. 무인 실행 2회 처리를 「최소 DAG」로 정함(12월 11일 데이터 엔지니어링·인프라(주영) 결정)
    - 수집분은 EC2 로컬 디스크 `/var/lib/signal/data`에만 저장. EC2 환경 파일의 `RAW_ROOT`(S3 주소)는 이 작업에서만 로컬 경로로 바꿈
    - 인증키는 작업이 SSM Parameter Store에서 읽어 수집기 프로세스의 환경 변수로만 넘김(`docs/architecture.md` 4-2)
    - 첫 실행은 9월 30일 접수분부터. 실행당 새 본문 PDF는 수집기 기본 상한 500건까지이고, 상한에 닿은 실행도 성공으로 끝나 다음 실행이 이어 받음
    - 재시도 0회(재시도로 성공한 실행을 「연속 성공」으로 세지 않기 위함), 실행 제한 4시간
  - `docs/architecture.md` 「구축 상태」에 최소 DAG 행 추가
  - 확인: Airflow 2.11.2에서 DAG 해석 오류 없음. 대역 명령으로 작업을 실행해 정상 종료, SSM 읽기 실패, 수집기 종료 코드 1의 세 경우에 작업 상태가 각각 성공·실패·실패로 나옴
- 바꾸지 않은 것
  - 수집기·추출기·적재 코드. 설계의 운영 DAG `signal_extract`·`signal_score`는 그대로 없음
  - `docs/pipeline-quality-report.md`: EC2 스케줄 실행 2회 뒤에 실행 기록과 한계를 반영
  - EC2에서의 실제 DART 호출은 아직 확인하지 않음

## 2026-12-11 — DART 본문 PDF를 금투협 공시 첨부에서 받도록 수집기 변경(이슈 #132)

- 배경: DART 공개 뷰어(`dart.fss.or.kr`)가 AWS 출발 연결에 응답하지 않음(EC2·CloudShell). OPEN DART API는 응답함
- 바꾼 것
  - `collectors/kofia.py` 신설: 금투협 공시 목록·첨부 목록·다운로드, DART 문서와 금투협 공시 연결(표지 XML 펀드코드 우선, 없으면 정규화한 펀드 이름, 공시일 7일 안, 가장 가까운 날의 공시 묶음이 둘 이상이면 고르지 않음)
  - `collectors/dart.py`: 문서 완료 조건을 「표지 XML + 본문 PDF」로 바꿈. 뷰어 목차·표지 HTML 요청 제거. 실행 시작 때 금투협 목록을 받고, 못 받으면 문서를 처리하지 않고 실패로 끝냄. 못 찾은 문서는 영구 실패로 기록하고 요약 `body_not_found`에 남김. 본문 PDF `.meta.json`에 실제 출처(`origin`) 기록
  - `common/http.py`: POST, 인증서 검증 설정(`verify`) 추가. 재시도·결과 분류는 GET과 같음
  - `src/signal_pipeline/certs/`: 금투협 다운로드 서버가 보내지 않는 중간 인증서(GlobalSign RSA OV SSL CA 2018). 검증을 끄지 않음
  - `parsing/risk_grade.py`: 위험등급 출처를 표지 HTML에서 표지 XML로 바꿈. 표지 XML이 없거나 등급이 없거나 여럿이면 본문 PDF 1~2쪽(pdfplumber). PDF에서는 「n등급으로 분류」 문장도 읽음(12월 11일 주영 결정)
  - 테스트: `tests/test_kofia.py` 신설, `tests/test_dart.py`·`tests/test_http.py`·`tests/parsing/test_risk_grade.py` 갱신
  - 문서: `docs/data-sources.md` 「DART」 수집 경로·주의점·미결, `docs/architecture.md` 구축 상태·6절, `docs/pipeline-flow.md` 수집 그림
  - 설계 문서의 공개 뷰어·표지 HTML 설명: `docs/schema.dbml`·`docs/schema-catalog.md`(파일 역할·`dcm_no` 설명), `docs/data-model.md`, `docs/storage-and-failure-rules.md`(경로 예시, DART와 소스 간 중복), `docs/README.md` 확인 필요 4번(Referer 확인 불필요), `docs/data-sources.md` 미결의 Referer 행 삭제
- 실측(9월 투자설명서 513건, 로컬 원본과 금투협 목록 원본으로 오프라인 재현)
  - 금투협 공시 연결: 펀드코드 317, 이름 97, 못 찾음 99(19%), 고르지 않음 0
  - 위험등급: 494건 판정(표지 XML 293, 본문 PDF 201), 결측 19건(하위펀드별 등급 17, 표기 없음 2). 기존 표지 HTML 판정과 겹치는 493건 모두 같음
- 실수집(12월 11일 로컬, 9월 1일 접수분, 본문 PDF 상한 5건): 요청 17건 모두 첫 시도 성공. 금투협 목록 9,758행을 잘림 없이 받음(응답의 전체 건수와 행 수 같음). 본문 PDF 5건 모두 펀드코드로 찾았고 기존 DART 본문 PDF와 sha256 같음
- CodeRabbit 리뷰 반영(PR #133): 압축 데이터가 깨진 표지 XML을 표지 없음으로 읽음(`zlib.error`). 표지 요청이 일시 실패하면 본문 PDF를 다음 실행으로 미룸. 금투협 목록에 전체 건수 태그가 없으면 잘린 응답으로 봄(설계 문서의 완전 응답 기준과 맞춤). `docs/data-sources.md` 기준일 날짜 형식
- 검증: pytest 425 통과(리뷰 반영 회귀 테스트 3건 포함. 고치기 전 코드에서는 3건 모두 실패. DB 테스트 55건은 로컬에서 DB 없이 건너뛰고 CI에서 실행), ruff, `@dbml/cli` dbml2sql 파싱 통과. 변환한 SQL에서 주석을 빼면 dev와 같음(표·칼럼·enum 변경 없음). `git diff --check` 통과
- 바꾸지 않은 것
  - 이전에 받은 `viewer_tree`·`cover_html` 파일, `loading/local_load.py`의 역할 매핑
  - `docs/schema.dbml`의 표·칼럼·enum 값(설명 문구만 고침)
  - 위험등급 CSV 칼럼과 결측 사유 코드(`NO_COVER`는 표지 XML과 본문 PDF가 모두 없다는 뜻으로 바뀜. 본문 PDF를 읽지 못하면 `PDF_UNREADABLE`)

## 2026-12-11 — 품질 리포트 미결 2건 결정 반영

- 바꾼 것
  - `docs/pipeline-quality-report.md` 4절·미결: LLM 4필드 추출 50건 수동 채점 정확도 표는 넣지 않고 「사람 채점 정확도 미측정」으로 기재(12월 11일 PM 결정, 채점표가 없고 범위를 넓히지 않음). 예산 동작 1% 시험은 12월 17일 이후 수행, 리포트에는 「미시험」으로 기재(12월 11일 PM 결정, 시험 중 운영 EC2·RDS가 멈춤)
- 바꾸지 않은 것
  - 무인 실행 2회 처리 미결 행(데이터 엔지니어링·인프라(주영) 회신 대기)

## 2026-12-10 — 축 4 v2 실행·잔차 재계산·대시보드 게시본 교체(이슈 #128)

- 바꾼 것
  - 축 4 v2 실행(RDS, `exports/runs/score-20261210T130234Z-ff1b/`): 504건·5,040칸, 규칙 위반 0건. v1 실행과 다른 칸은 3.3 「없음」→「있음」 53칸
  - 잔차 `exports/residual/axis4_residual__20261210.*`: 모형 A $R^2$ 0.097 → 0.176, 모형 B 0.433 → 0.533, 「없음」 0인 묶음 274 → 298. 회귀 474묶음·제외 15개는 같음
  - 대시보드 게시본 `exports/runs/score-20261210T130234Z-ff1b/`를 새 키로 올리고 `exports/official.json`을 v2로 교체(12월 10일 PM 결정: 가리킴 파일만 덮어쓰기 예외, 버킷 버전 관리로 이전 버전 복구 가능). S3에서 대시보드 로더로 읽기 확인(대표 489건, 판정 4,890칸)
  - `docs/pipeline-quality-report.md` 상태·2-4절·2-6절·4절, `docs/axis4-sanction-case-table.md` 4절에 v2 결과 반영
- 바꾸지 않은 것
  - 파트 B: 축 4 판정을 쓰지 않아 다시 계산한 결과가 12월 2일 파일과 같음. 12월 2일 파일을 그대로 게시본에 씀
  - 사례표 1~3절과 감사 표본(판정 당시 v1 실행 기준)

## 2026-12-10 — 축 4 3.3 규칙 수정(키워드 자산 v2)과 품질 리포트 결정 반영(이슈 #128)

- 바꾼 것
  - `src/signal_pipeline/scoring/keywords/axis4_v2.json`: 3.3 「등급 체계의 뜻」에 칸이 흩어진 등급표 패턴 2개 추가(PR #129). 다른 항목 패턴은 v1과 같음
  - `docs/axis4-sanction-case-table.md` 4절: v2 재측정 결과(감사 표본 전체 정밀도 0.60 → 0.88, 504건 3.3 「없음」 56건 → 3건)
  - `docs/pipeline-quality-report.md`: 12월 10일 PM 결정 3건(3.3 수정, 사람 판정 요청 안 함, 축 1·2 이해도 검증 범위 제외)을 2-6절·4절·미결에 반영
- 바꾸지 않은 것
  - 공식 축 4 결과와 대시보드 게시본(이 항목 작성 시점에는 v1. 같은 날 위 항목에서 v2로 바꿈)
  - 판정 코드 `axis4_rules.py`, 규칙 버전 `axis4-rules-v1`

## 2026-12-08 — 파이프라인 품질 리포트 최종판 초안과 완성 문서 3종 갱신(이슈 #127)

- 기준: Project-Management `docs/05-timeline.md` 6절 완료 판정 기준(완성 파이프라인 문서 3종)
- 바꾼 것
  - `docs/pipeline-quality-report.md`: 최종판 초안. 2-5 파트 B v0, 2-6 축 4 제재 검증과 감사 정밀도(잠정, LLM 판정), 2-7 AWS 이전(RDS·S3·대시보드 S3 전환·예산 동작·Airflow DAG 0개), 3절 테스트 수치, 4절 알려진 한계, 17차 회의 결정 대기 항목을 미결로
  - `docs/architecture.md`: 「구축 상태(12월 8일)」 절 추가, 제목에서 「초안」 제거, 8절 RDS 합격 기준 행 갱신
  - `docs/data-model.md`: 상태 표에 운영 적용(RDS Flyway V1, 불일치 0건) 행 추가
  - `docs/README.md`: 품질 리포트를 읽는 순서 11로 추가
- 바꾸지 않은 것
  - 코드, `docs/schema.dbml`, `db/migrations/`
- 실측(12월 8일): `uv run python db/verify_schema_ddl.py` 불일치 0건, `uv run pytest` 387개 통과·55개 생략

## 2026-12-02 — 대시보드 파트 B v0 잠정 표시와 5단계 등급 반영(이슈 #117)

- 기준: Project-Management `docs/05-timeline.md` 12월 2일 PM 결정(v0 지표 보완 전 잠정 표기, 민감도 기준 미달 시 축별 점수 함께 표시와 5단계 등급)
- 바꾼 것
  - `dashboard/constants.py`: `PART_B_PROVISIONAL_TEXT` 추가
  - `dashboard/app.py`: `has_part_b`가 참일 때 화면 1(KPI 카드·파트 B 탭)과 화면 2(구역 B)에 지표 보완(v1) 전 잠정 값(v0) 경고 문구, 축별 원지표(`axis1_raw`, `axis2_raw`), 5단계 등급(`part_b_grade_5`), 층내 백분위, 모형 B 잔차를 함께 표시
  - `tests/dashboard/test_dashboard_contract.py`: `AppTest`로 `has_part_b=True`일 때 화면 1·2 잠정 안내 노출과 예외 0건을 검증하는 `test_app_renders_part_b_provisional_notice` 추가
- 바꾸지 않은 것
  - `dashboard/build_exports.py`, `src/signal_pipeline/scoring/part_b.py`
- 검증: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`, `uv run --with-requirements dashboard/requirements.txt pytest tests/dashboard`, 로컬 번들(`../signal-data/exports/dashboard`) 대상 3화면 `AppTest`

## 2026-12-02 — 파트 B v0 가중치 민감도 분석 모듈과 리포트 추가(이슈 #119)

- 기준: Project-Management `docs/05-timeline.md` 6절(12월 2일 PM 결정: 몬테카를로 1,000회·시드 `20261202`·통과 기준 고정), 분석·리서치(민석) 가중치 제안서
- 바꾼 것
  - `src/signal_pipeline/scoring/part_b_sensitivity.py` 신설: 기준집단 전체·층내 백분위·모형 B 잔차 대상 몬테카를로 1,000회(`random.Random(20261202)`, `0.25~0.75`), 고정 시나리오 7개 + 2-1 흔한 용어(50% 이상 문서 등장 23개) 제외 시나리오 구현, `--expect-sha256` 검증 및 고속 모형 B 잔차 투영기 포함
  - `tests/scoring/test_part_b_sensitivity.py` 신설: 순위 상관·고속 잔차 투영기·시나리오·시드 재현성·sha256 검증·통과 기준 판정 테스트 6개 추가
  - `docs/part-b-sensitivity-report.md` 신설 및 `docs/README.md` 링크 추가: 「v0 잠정, 기준 미달이므로 축별 점수 함께 표시와 5단계 등급 적용」 결론과 실측 표·v1 교체 계획 기록
- 바꾸지 않은 것
  - `src/signal_pipeline/scoring/part_b.py`, `src/signal_pipeline/scoring/residual.py`, `pyproject.toml`
- 실측(12월 2일, v0 기준 489건 중 OK 486·층내 6개 층 420·잔차 474):
  - 전체 기준집단: 순위 상관 중앙값 0.899(미달)·하위 5% 0.754(미달)·상위 10% 유지율 71.4%(통과)
  - 층내 백분위(30개+ 층 중앙값): 순위 상관 중앙값 0.902(통과)·하위 5% 0.778(미달)·상위 10% 유지율 72.1%(통과)
  - 모형 B 잔차: 순위 상관 중앙값 0.934(통과)·하위 5% 0.852(통과)·상위 10% 유지율 75.0%(통과)
  - 출력: `../signal-data/exports/part_b/part_b_sensitivity_part-b-v0__20261202.{csv,json}`
- 검증: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`, `uv run --with-requirements dashboard/requirements.txt pytest tests/dashboard`

## 2026-12-02 — 파트 B v0 점수·백분위·잔차 계산과 대시보드 내보내기 연결(이슈 #115)

- 기준: Project-Management `docs/05-timeline.md` 12월 2일 PM 결정(파트 B v0 고정과 v1 교체 규칙), 분석·리서치(민석) 가중치 제안(계층형 동일 가중)
- 바꾼 것
  - `src/signal_pipeline/scoring/part_b.py` 신설: 축 1·2 결과 CSV(sha256 고정)와 축 4 잔차 CSV의 펀드 묶음 목록으로 대표 문서별 파트 B 점수(백분위 계층형 동일 가중), 층내 백분위(위험등급 × ETF, 고유 펀드 30개 미만 층은 비움), 5단계 등급, 모형 B 잔차를 계산. 잔차 제외는 등급 없음·대표 문서 동률·축 1·2 판정 불가(축 4 전용 「있음+없음 0」은 쓰지 않음)
  - `dashboard/build_exports.py`: `--part-b-csv` 추가. 펀드 묶음·대표 접수번호가 모두 맞아야 `part_b_*`·`axis1_raw`·`axis2_raw`를 채우고 `has_part_b`를 참으로 씀
  - 테스트: `tests/scoring/test_part_b.py` 5개, `tests/dashboard/test_dashboard_contract.py` 1개 추가
- 바꾸지 않은 것
  - 축 1·2 원지표 계산(데이터 사이언스(다빈) 노트북, v1 마감 12월 5일), `residual.py`
- 실측(12월 2일, v0 = 11월 25일 노트북 결과 prep-8): 대표 문서 489건 조인 누락 0, OK 486·판정 불가 3, 층내 백분위 420건(6개 층), 잔차 474건, 모형 B 결정계수 0.544, 5단계 등급 97·97·98·97·97건. 대시보드 헤드리스 실행에서 3화면 예외 0건
- 검증: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`(380개 통과, 54개 생략), `uv run --with-requirements dashboard/requirements.txt pytest tests/dashboard`(8개 통과)

## 2026-11-29 — 파이프라인 품질 리포트 초안과 DBML-DDL 불일치 0건 검증기

- 기준: Project-Management `docs/05-timeline.md` 6절 완료 판정 기준(파이프라인 문서 3종 존재, 스키마 정의와 실제 DDL 불일치 0건)
- 바꾼 것
  - `db/verify_schema_ddl.py` 신설: `docs/schema.dbml`과 `db/migrations/V1__erd_v2_2.sql`의 표 17개·칼럼 236개·`NOT NULL` 127개·`Enum` 27종(30칼럼) `CHECK` 값 집합·무스키마 표 0건을 전수 대조
  - `tests/test_ddl_tables.py`: 기존 표 이름 대조에 칼럼·`NOT NULL`·`Enum`·무스키마 표 불일치 0건 검증 추가
  - `docs/pipeline-quality-report.md` 신설: 완성 파이프라인 문서 3종 중 품질 리포트 초안(스키마-DDL 정합성, `prep-7→8→9` 절 분할, LLM 추출·`fee-table-v1`, 표지 위험등급·`fund_key`, 축 4 99/100·잔차 회귀 474묶음 실측 통합, 12월 16일 전 채울 항목 정리)
- 바꾸지 않은 것
  - `docs/schema.dbml`, `db/migrations/V1__erd_v2_2.sql`
- 실측(11월 29일): `uv run python db/verify_schema_ddl.py` → 표 17, 칼럼 236, `NOT NULL` 127, `Enum` 27종(30칼럼), 무스키마 표 0, 불일치 **0건**
- 검증: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest tests/test_ddl_tables.py` 통과

## 2026-11-28 — 대시보드 연결·내보내기 계약·3화면 와이어프레임과 Streamlit 프로토타입(이슈 #104)

- 기준: `docs/architecture.md` 1절·5절·8절, signal-infra `docs/storage-design.md` 3.9절, `docs/io-schema.md` 「CDI 출력 요구」·「공개 식별자 규칙」, 11월 28일 PM 결정(파일 원천 선착수, 분쟁 탐색 뷰 대신 축 4 제재 사례표, 대시보드 연결 담당 데이터 엔지니어링·인프라(주영) 재배정)
- 바꾼 것
  - `docs/dashboard-design.md` 신설: 연결 방식(A'안: Streamlit Community Cloud + S3 `exports/` 읽기 전용, 로컬 파일 선착수 후 S3 전환), 앱 코드 위치(`signal-pipeline` 안 `dashboard/` 폴더, `dashboard/requirements.txt` 분리), `exports/` Parquet·JSON 계약(`official.json`, `dashboard_documents.parquet`, `axis4_judgments.parquet`, `residual_summary.json`, `sanction_validation.parquet`, `sanction_summary.json`, 파트 B·쉬운 문장 변환 슬롯 `section_scores.parquet`), 문서 전문 제외 결정, 3화면 와이어프레임 초안, 로컬 → S3 전환 절차와 완료 판정 전수 대조 체크리스트
  - `docs/architecture.md` 1절·5절·8절: 대시보드 연결·저장소 위치 확정 반영, 해소된 미결 2행 제거
  - `docs/README.md`: 읽는 순서 10번에 `dashboard-design.md` 추가
  - `dashboard/` 신설: `constants.py`(점검표 v0 10항목 메타·공개 금지 칼럼 검사), `build_exports.py`(로컬 CSV·JSON → `official.json` + Parquet 변환 CLI, SHA-256·항목 건수 불일치 0건 검증, 내부 경로 제거), `data_loader.py`(로컬 경로와 `s3://` 공통 로더), `app.py`(3화면 Streamlit 프로토타입), `requirements.txt`, `README.md`
  - `tests/dashboard/test_dashboard_contract.py`: 계약·공개 식별자·전수 대조·Parquet 왕복 테스트 6개
- 바꾸지 않은 것
  - `pyproject.toml`·`uv.lock`: EC2 가상환경(2GB 메모리)과 기존 CI(`uv sync --locked`)를 건드리지 않기 위해 대시보드 의존성을 `dashboard/requirements.txt`로 분리
  - DB 스키마·DDL, signal-infra `docs/storage-design.md`(추후 별도 저장소에서 3.9절 반영)
- 실측(11월 28일, 로컬 내보내기 기준: 펀드 묶음 489개, 대표 문서 489건×10항목=4,890행, 운용사 제재 대조군 35곳)
  - `build_exports.py` 실행 결과(`../signal-data/exports/dashboard/`): 입력 SHA-256 일치, 잔차-판정 항목 건수 불일치 0건. 전체 번들 크기 약 685KB(`dashboard_documents.parquet` 29KB, `axis4_judgments.parquet` 649KB, `sanction_validation.parquet` 4.4KB, JSON 2.9KB)
  - 헤드리스 Streamlit AppTest로 3화면 전체(화면 1 지표·분포·잔차 상위 목록, 화면 2 상품 상세·10항목 펼치기, 화면 3 항목별 분해·쉬운 문장 슬롯·제재 검증 표) 예외 0건 렌더링 확인
- PR #108 CodeRabbit 리뷰 반영(11월 29일): 화면 2 빈 필터 시 전체 대체 대신 결과 없음 안내, 화면 3 쉬운 문장 변환에 공통 문서 필터 적용, `build_exports.py` 스테이징 디렉터리 완성 후 비덮어쓰기 게시 및 실패 시 기존 번들 보존, 대시보드 IAM `s3:ListBucket`(`exports/*` 접두어 제한) 명시
- 검증: `uv run ruff check .`, `uv run ruff format --check .` 통과. `uv run pytest` 316개 통과, 54개 생략(DB·선택 의존성). `uv run --with-requirements dashboard/requirements.txt pytest tests/dashboard/test_dashboard_contract.py` 7개 통과

## 2026-11-28 — CI Flyway 검증을 슈퍼유저가 아닌 DB 소유자 계정으로(이슈 #103)

- 기준: 이슈 #103, PR #89 리뷰(PM(대현), 11월 22일). RDS에서는 슈퍼유저가 아닌 DB 소유자 `signal_owner`로 마이그레이션함(`docs/data-model.md` 「운영 규칙」)
- 바꾼 것
  - `.github/workflows/ci.yml` `test` 작업의 마이그레이션 확인 단계: `postgres` 슈퍼유저로 `postgres` DB에 적용하던 것을, 서비스 컨테이너에 만든 `signal_owner`(슈퍼유저·DB 생성·역할 생성 권한 없음)가 소유한 `signal` DB에 적용하는 것으로 교체
  - 두 번째 `migrate`의 적용 건수를 `-outputType=json`의 `migrationsExecuted`로 읽어 0이 아니면 실패
  - 세 스키마가 있고 표가 1개 이상인지, 세 스키마와 그 안의 표·뷰·시퀀스, 이력 표 `public.flyway_schema_history`의 소유자가 모두 `signal_owner`인지 확인
  - `docs/data-model.md` 「운영 규칙」에 CI 확인 조건 한 줄 추가
- 바꾸지 않은 것
  - 슈퍼유저로 적용하는 단계는 두지 않음. RDS와 같은 조건의 확인만 남김(11월 28일 데이터 엔지니어링·인프라(주영) 결정)
  - `public` CREATE 권한만 받은 계정이 실패하는지는 CI에서 확인하지 않음. PostgreSQL 권한 동작이라 저장소 코드와 관계없고, 11월 20일 로컬 확인 기록이 `docs/data-model.md`에 있음(11월 28일 데이터 엔지니어링·인프라(주영) 결정)
  - pytest가 쓰는 `signal_test` DB와 `TEST_DATABASE_URL`
- 검증: 로컬 PostgreSQL 16 임시 컨테이너에서 `ci.yml` 단계 본문을 그대로 실행(Docker 네트워크와 주소만 로컬에 맞춤). 첫 `migrate` V1 적용, 두 번째 적용 0건, `validate` 통과, 스키마 3개·표 17개, 소유자 모두 `signal_owner`. `postgres`가 만든 표를 하나 넣으면 소유자 확인이 그 표를 잡는 것도 확인

## 2026-11-28 — 축 4 없음 비율의 위험등급 통제 잔차 회귀 초안(이슈 #100)

- 기준: `docs/scoring-and-population.md` 「저장 단위와 계산 단위」(관측 단위 = 고유 fund_key), 「위험 요약」(운용사 공통 교란 → 운용사 고정효과). 묶음 규칙은 `matching/fund_key.py`
- 바꾼 것
  - `scoring/residual.py`: 펀드 묶음마다 대표 투자설명서 1건(가장 늦게 접수, 같으면 document_id가 큰 문서)의 축 4 「없음 비율」 = 없음 ÷ (있음 + 없음)을 종속변수로 OLS. 판정 불가·적용 대상 아님은 분모에서 뺌
    - 모형 A: 절편 + 위험등급 더미(기준 1등급) + ETF 여부(보고서명에 「상장지수」)
    - 모형 B: 모형 A + 운용사 고정효과
    - 잔차 상위 목록의 기본은 모형 B, 모형 A는 함께 냄(11월 28일 PM 결정). 근거: 설계 문서의 운용사 고정효과 결정. 모형 A 잔차는 문서 양식이 나쁜 운용사에 몰림
    - 제외: 대표 문서 동률(최신 접수일에 문서가 여럿이면 ID 순서로 고르지 않음, 「기준일과 대표본 선택」 4번의 AMBIGUOUS_DOCUMENT), 대표 등급 없음(MISSING·CONFLICT·FOREIGN_UMBRELLA), 판정값 없음, 있음+없음 0
    - 입력 검사: 판정 CSV의 접수번호가 DB 투자설명서와 같은 집합이고 문서마다 10항목인지. 아니면 중단
    - 요약 JSON에 실제 기준등급(`base_grade`) 기록. JSON 쓰기가 실패하면 이번 실행에서 만든 CSV만 지움
    - 묶음은 메모리에서 다시 계산하고 DB에 쓰지 않음(메인 로컬 DB에는 `staging.fund_group`이 비어 있음)
    - OLS는 순수 파이썬(정규방정식, 가우스-조르단 소거, 선형종속 열은 계수 없음). 새 의존성 없음
    - 출력: `{data_root}/exports/residual/axis4_residual__YYYYMMDD.csv`(묶음별 판정 개수·없음 비율·두 모형의 적합값과 잔차·제외 사유), 같은 이름의 `.json`(건수·R²·계수·입력 파일 sha256). 새 파일만 씀
  - 테스트 9개(`tests/scoring/test_residual.py`)
- 바꾸지 않은 것
  - 설계 문서. 「없음 비율」은 파트 A 요약 수치(미결)를 정한 것이 아니라 분석용 초안 정의
  - DB 스키마와 적재. 잔차 저장 위치(표 신설 또는 manifest 파일, 결정 대기 C)는 정하지 않음
- 실측(11월 28일, 로컬 DB 투자설명서 504건, 축 4 판정 11월 24일 실행분)
  - 펀드 묶음 489개 중 474개 회귀. 제외: 외국 엄브렐러 11, 대표 문서 동률 2, 10항목 모두 판정 불가 2
  - 없음 비율 0인 묶음 274개(58%). 나머지는 대부분 0.1~0.2(없음 1~2개)
  - 모형 A R² 0.097. 등급 계수 -0.026~+0.018로 작고 방향이 일정하지 않음, ETF +0.031
  - 모형 B R² 0.434(운용사 35곳, 묶음 1개인 운용사 5곳은 잔차 0). 축 4 차이의 큰 부분이 운용사 단위에서 나옴
  - 검산: 잔차와 각 설명변수의 곱의 합 0(소수점 다섯째 자리 안), 판정 개수를 원본 CSV에서 다시 센 값과 불일치 0건
- 한계: 기준일 인자가 없음(가장 늦은 접수일 9월 29일, 실행일 전). ETF는 보고서명 「상장지수」로만 판정(로컬 DB에 KRX 확인 매칭 표가 비어 있음). 표준오차를 계산하지 않음. 정규방정식 풀이라 연속 변수가 많아지면 QR로 바꿔야 함. 종속변수가 0·0.1·0.2 몇 값에 몰려 OLS 잔차의 분포 가정이 맞지 않음
- 검증: `uv run ruff check src tests`, `ruff format --check` 통과. `uv run pytest` 320개 통과, 53개 생략(DB 연결이 필요한 테스트)

## 2026-11-28 — 제2부 10절·13절 쉬운 문장 변환과 의미 보존 검사 구현(이슈 #106)

- 기준: `docs/scoring-and-population.md` 「축 1~3 검증: 사람 이해도 조사」의 쉬운 문장 변환(11월 25일 PM 결정)
- 바꾼 것
  - `src/signal_pipeline/scoring/rewrite_check.py`: 순수 함수 의미 보존 검사(`check_meaning_preservation`). 원문과 변환문에서 비율(`%`, `bp`), 위험등급(1~6등급, 누락·신규 생성 모두 차단), 원금손실·원본 비보장 고지, 10절(투자위험)·13절(수수료) 점검표 핵심 개념어를 대조해 하나라도 빠지면 `passed = False`로 표시 차단
  - `src/signal_pipeline/scoring/rewrite.py`: `BedrockClient` 기반 쉬운 문장 변환 실행기(`rewrite_one`, `run_batch`, CLI `--dry-run`·`--budget-usd` 필수, 기존 출력 파일 덮어쓰기 거부, `model`·`prompt_sha256`·`input_sha256`·토큰·비용 기록)
  - `src/signal_pipeline/scoring/prompts/easy_rewrite_v1.md`: 쉬운 문장 변환 시스템 프롬프트
  - `tests/scoring/test_rewrite.py`: 의미 보존 검사·모의 클라이언트 배치 실행·예산 상한 중단 테스트 11개
- 바꾸지 않은 것
  - DB 스키마·DDL, 점수 산출 기준집단(변환문은 표시와 검증에만 씀)
  - 실제 Bedrock API 호출(축 1·2 절별 백분위 상위 목록 확정 뒤 파일럿 실행)
- 검증: `uv run ruff check .`, `uv run ruff format --check .` 통과. `uv run pytest tests/scoring/test_rewrite.py` 11개 통과

## 2026-11-28 — 축 1·2 검증용 LLM 이해도 평가 실행기 구현(이슈 #107)

- 기준: `docs/scoring-and-population.md` 「축 1~3 검증: 사람 이해도 조사」의 LLM 이해도 평가(11월 25일 PM 담당 신설)
- 바꾼 것
  - `src/signal_pipeline/scoring/llm_comprehension.py`: 문항 JSONL 입력을 문서 미제공(`without_doc`)·문서 제공(`with_doc`) 독립 세션으로 각각 호출해 정답률 차이(`info_gain`)를 계산하는 실행기. 최대치 효과 플래그(`ceiling_effect_flag`, 기준 0.75), 입력 잘림 탐지·차단(`--max-input-chars`, `--fail-on-truncation`), 재현 메타(`model`, `prompt_sha256`, `temperature=0`, `seed`, `repeats`, `grading_rule`), CDI 백분위 vs `info_gain` 스피어만 상관, `--dry-run`·`--budget-usd` 필수·덮어쓰기 거부 포함
  - `src/signal_pipeline/scoring/prompts/llm_comprehension_v1.md`: 객관식·단답형 JSON 응답 프롬프트
  - `tests/scoring/test_llm_comprehension.py`: 채점 정규화·독립 세션 격리·최대치 효과·입력 잘림 차단·스피어만 상관·예산 상한 중단 테스트 6개
- 바꾸지 않은 것
  - DB 스키마·DDL, 실제 문항 세트(분석·리서치(민석)와 사람 이해도 조사 문항 공유 후 파일럿 20건 실행)
- 검증: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest tests/scoring/test_llm_comprehension.py` 6개 통과

## 2026-11-28 — 비대면 앱 2종(mPOP·한투) 실측 양식과 축 4 잔차 사전 근거 추출(이슈 #105)

- 기준: Project-Management `docs/05-timeline.md` 6·8절(11월 28일 PM 결정: 실측 앱 삼성증권 mPOP·한국투자증권 앱 2종, 실측 마감 12월 2일, 근거 연결 마감 12월 9일), `docs/scoring-and-population.md` 「점검표 v0 판정 대상」
- 바꾼 것
  - `docs/app-onboarding-audit.md` 신설: 대표 문서 489건의 축 4 10항목 누락 집계, 모형 B 잔차 상위 10개 펀드 묶음, 삼성자산운용·한국투자신탁운용 실측 후보 7건, 앱 2종 × 펀드·ELS 7단계 실측 기록표, 금소법 19조 점검표 v0 대조 매트릭스, 12월 9일 마감용 개선안 항목-근거 연결표 초안(5개 항목)
- 바꾸지 않은 것
  - 코드·DB 스키마·잔차 산출 파일(실측 전 사전 시트 작성)
- 검증: `git diff --check` 통과

## 2026-11-28 — 수수료 표 정리본 입력과 클래스별 근거, 표 값 보정(이슈 #99)

- 기준: 이슈 #99, `docs/io-schema.md` 「`fee_structure`」, 15차 미팅 안건 4(수수료 값 열 오류)
- 바꾼 것
  - `parsing/fee_table.py`, `parsing/fee_table_rows.py`: 제2부 13절 쪽(절 문자 범위 → `structure.json` `page_starts`)의 PDF 표를 pdfplumber 기본 `find_tables()`로 읽어 정규화. 쪼개진 머리글·클래스 이름 합치기, 빈 열 제거, 전치 표·세로 단일 클래스 표 변환, 다음 쪽으로 이어지는 표 잇기, 비수수료 표 제외. 출력 `derived/{raw_sha256}/fee-table-v1/fee_tables.json`(새 파일만). 절 데이터를 다시 적재하지 않으려고 파서 버전(prep-9)과 별도 버전으로 둠
  - `extraction/fee_input.py`: 정리본(status OK)을 「클래스 이름: 열 이름=값; …」 줄로 바꿔 `fee_structure` 입력 끝에 붙임(입력에 제2부 13절이 있을 때만). 칸을 「|」로 나눈 첫 형식은 20건 시험에서 총보수 일치 57%라 열 이름을 값마다 붙이는 형식으로 바꿈(같은 20건 82%)
  - 표 값 보정(`fee_input.correct`, 변환 단계): `total_fee`는 「총보수」 열, `peer_total_fee`는 「동종유형」 열 값으로 바꿈. 모델이 「총보수·비용」을 총보수로 고르는 오류를 막음(11월 28일 PM 결정). 클래스 맞춤: 공백 없는 이름이 정확히 같은 행 하나, 없으면 짧은 쪽이 긴 이름 안의 클래스 코드(「(A)」 또는 맨 앞 「A(…)」)인 행 하나. 이름으로 못 맞춘 클래스는 행 수가 같고 이름으로 맞춘 클래스가 모두 같은 순서의 행일 때만 같은 순서의 행. 못 맞추면 모델 값 유지(Codex 반대 관점 리뷰 반영: 「A」가 「…(Ae)」에 글자로만 들어 있어도 맞추던 문제). 셀이 「-」이면 두 값 모두 null, 빈 칸은 총보수는 모델 값 유지·동종유형은 null(CodeRabbit 리뷰 반영. 동종유형 빈 칸에서 모델 값을 남기면 15개 중 대부분이 기타비용·총보수를 옮긴 값이었음)
  - 클래스별 근거(`convert.py`): 정리본이 붙은 입력은 프롬프트가 클래스마다 근거 1개(클래스 이름 셀)를 요구. 위치를 찾은 근거만 남기고 1개 이상이면 FOUND, 못 찾은 수와 남은 근거의 원래 순번(= 클래스 순번)은 `notes`. 처음 구현(근거 수 < 클래스 수 또는 근거 하나라도 못 찾으면 실패)은 전체 실행에서 수수료 실패 20 → 128건(126건이 이전 FOUND)이라 부분 허용으로 바꿈(11월 28일 PM 결정)
  - `request.json`에 `fee_table`(경로·sha256), 실행 설정에 `fee_table_version`·`fee_table_inputs`
  - 프롬프트 `prompts/fee_structure.md`에 정리본 읽는 법 추가
  - 조각 일치(`align.py`)에서 조각 사이에 날짜가 끼면 거부. 수익률 표(설정일 뒤 수익률 숫자)의 펀드·클래스 이름을 근거로 잇던 문제. 11월 28일 조각 일치 근거 검토 10건 중 틀림 2건이 이 경우였고, 최종 실행의 조각 일치 FOUND 79건 중 21건이 같은 경우였음
  - 테스트: `tests/parsing/test_fee_table.py` 9개, `tests/extraction/test_fee_input.py` 11개
- 바꾸지 않은 것
  - 정수만 적힌 셀을 보수 값으로 인식하는 변경(CodeRabbit 제안). 적용하면 143개 문서의 정리본에 717행이 늘었는데, 투자기간별 총비용 예시 표(「1년」, 「2년」 행, 천 원 단위 정수)였음
  - 정리본이 없는 문서(표를 못 읽음)의 입력과 근거 규칙. 근거 1개 이상, 하나라도 못 찾으면 실패(현행)
  - 다른 세 필드의 입력·프롬프트. 실행에서 재사용됨
  - 절 분할 파서 버전(prep-9)
- 실측(11월 28일, 로컬 DB 투자설명서 504건)
  - 표 읽기 가능성(LLM 없음): 13절 쪽 표를 행 단위로 읽을 수 있는 문서 420건(83%). 결과는 이슈 #99 댓글
  - 정리본: OK 457, 표는 있으나 정리 실패 38, 13절 없음 3, 표 없음 3, PDF 없음 2, 같은 PDF 중복 1. 13절 쪽 처리 문서당 약 0.1초(8개 병렬 44초)
  - 수수료 실패 20건으로 시험(2회, 0.37달러): 17건 FOUND
  - 전체 재추출(수수료 500건 새 호출, 5.02달러), 부분 허용 규칙 재사용 실행(실패 건만 재호출, 0.43달러), 매칭 규칙 보완 뒤 재사용 실행(0.05달러). 날짜 거부 규칙 뒤 재사용 실행(0.03달러), CodeRabbit 반영 뒤 재사용 실행 2회(0.06달러). 합계 5.96달러. 최종 실행 `extract-20261128T074145Z-a99f`, 축 4 `score-20261128T074926Z-60b3`
  - 수수료 상태: FOUND 495, FAILED 2, UNDETERMINED 5, NOT_FOUND 2(11월 24일 실행은 FAILED 20)
  - 날짜 거부 규칙: 상태 변화 0건, 날짜가 낀 근거 26 → 5개, 근거 위치가 바뀐 FOUND 24건
  - 총보수 셀 「-」 → null 반영: 클래스 14개의 총보수가 null로 바뀜(축 4 변화 없음)
  - 표 값 보정 161건. 매칭 경로(보완 전 규칙, 클래스 단위): 정확히 같은 이름 1,844, 같은 순서 310, 포함 관계 125, 못 맞춤 356. 근거가 일부 클래스만 확인된 FOUND 117건, FOUND 전체 클래스 근거 확인 90.1%(3,314개 중 2,985개, 보완 전 실행 기준)
  - 축 4 재판정: 4.1 판정 불가 28칸 → 8칸. 바뀐 칸 26(4.1 판정 불가 → 있음 22, 있음 → 판정 불가 2, 없음 → 있음 1, 나2 판정 불가 → 있음 1). 정답 세트 10건 일치 99/100 유지
  - 남은 수수료 실패 2건: 후취판매수수료 비율 형식 오류 1, 근거에 여러 칸이 섞여 위치 못 찾음 1. 클래스가 많은 펀드는 출력 4,096토큰에서 잘릴 수 있음(이번 재호출에서는 성공)
- 한계
  - 정리본 행과 모델 클래스를 이름으로 맞추지 못하고 행 수도 다르면 보정하지 않음
  - 같은 값이 여러 클래스에 병합 셀로 한 번만 적힌 표는 첫 행에만 값이 들어감. 전치·세로 표는 다음 쪽으로 이어지는 표를 잇지 않음
  - 기간별로 보수가 내려가는 펀드는 첫 표(최초 기간) 값만 보정에 씀
  - 정리본 파일이 없는 장비에서 다시 돌리면 정리본 없이 조립되어 입력 해시가 달라지고 재호출됨. `request.json`의 정리본 sha256은 적재 검증에서 대조하지 않음. 정리본(`derived/…/fee-table-v1/`)을 S3에 함께 올려 보관
  - 세로 단일 클래스 표는 클래스 이름을 보고서명(펀드명)으로 둠. 한 열 아래 클래스가 여럿인 표를 이렇게 분류하면 행이 하나로 합쳐짐(Codex 리뷰 지적, 실측 사례는 확인하지 않음)
- 검증: `uv run ruff check src tests`, `ruff format` 통과. `uv run pytest` 332개 통과, 53개 생략(DB 연결이 필요한 테스트)

## 2026-11-25 — 축 1·2 검증 설계(사람·LLM 이해도)와 쉬운 문장 변환 기록

- 기준: `docs/scoring-and-population.md` 「축 1~3 검증: 사람 이해도 조사」(9월 29일 팀 논의 결론, 9차 미팅 확정 기록), Notion 검증 기획서(9월 30일)
- 바꾼 것
  - 「축 1~3 검증: 사람 이해도 조사」 절에 사람 이해도 조사(문서 6건, 18명), LLM 이해도 평가(문서 없이·문서와 함께 정답률 비교, 파일럿 20건), 쉬운 문장 변환(11월 25일 PM 결정)의 방법과 담당을 추가
- 바꾸지 않은 것
  - 절 제목. Notion 티켓이 이 제목으로 가리킴
  - 「CDI 지표 설계 권고(승인 아님)」 표의 「LLM 평가 조건·담당」 행(9월 23일 권고 기록)
- 검증: 문서 변경만 있어 실행한 명령 없음

## 2026-11-25 — 수수료 근거 위치 확인에 조각 일치 추가(이슈 #80)

- 기준: 이슈 #80, `docs/io-schema.md` 「필드별 `value` 구조」. 근거는 원문 절의 정확한 글자 범위여야 함
- 원인(11월 24일, 로컬 DB 투자설명서 504건, 저장된 응답 재변환): 수수료 근거 위치 확인 실패 51건 중 약 41건은 PDF 표에서 인용문이 줄바꿈이나 다른 열 숫자 때문에 여러 조각으로 갈라진 경우(「납입금액의」와 「1.0% 이내」 사이에 총보수 열이 낌, 클래스 이름이 줄에서 끊김). 입력에 없는 숫자를 모델이 지어낸 경우는 0건
- 바꾼 것
  - `extraction/align.py` `fragments`: 공백을 지우고 NFKC로 정규화한 텍스트에서 인용문의 모든 글자를 순서대로 찾음. 조각 사이 건너뛴 글자 160자 이하, 원문 구간 500자 이하, 조각 3글자 이상(끝에 남은 숫자·「%」·「이내」 제외). 유사도는 쓰지 않음. 숫자 중간을 자르지 않음(공백으로 떨어진 두 숫자는 붙이지 않음). 후보가 여럿이면 건너뛴 글자가 가장 적은 것
  - 거부 규칙: 구간에 인용에 없는 다른 클래스 이름이 통째로 있음, 조각 사이에 모델이 답한 클래스 이름의 일부가 아닌 클래스 표시(「C클래스」, 「(C-e)」)가 낌, 조각 사이에 인용에 없는 다른 수수료·보수 항목 이름이 낌
  - `extraction/convert.py` `_place`: 수수료 필드에서 기존 방법(정확, 공백 무시, 근사, 토큰 근접)이 모두 실패했을 때만 `fragments`를 씀. 근거 메모 「조각 일치(건너뜀 N자)」
  - 테스트 4개(`tests/extraction/test_convert.py`). 조각 일치를 끄면 찾기 테스트가 실패함을 확인
- 바꾸지 않은 것
  - 다른 필드. 조각 일치를 켜면 원금손실 고지·핵심 위험 문구의 기존 OK 행이 1건씩 바뀌어 수수료에만 씀(11월 24일 PM 결정)
  - 계약(`docs/io-schema.md`), 프롬프트, 클래스마다 근거를 요구하는 규칙(이슈 #80 원안은 별도 진행)
- 실측
  - 오프라인(11월 25일, 전부 새로 호출한 실행의 저장된 응답 재변환): 수수료 실패 91건 중 41건 복구, 기존 OK 404건 변화 0건. 거부 규칙 보강 전 55건 중 빠진 14건 가운데 10건은 원문 대조 결과 거부가 맞음(여러 클래스 값 목록에서 하나를 고른 경우, 다른 행 셀을 이은 경우). 나머지 4건은 리뷰 반영 규칙(다른 행의 값 칸, 경계에 걸친 다른 수수료 항목)으로 빠졌고 원문 대조는 하지 않음
  - 로컬 DB 재사용 실행(11월 25일, 504건): 재사용 1,870건, 호출 51건, 0.23달러, 적재 검증 위반 0. 수수료 실패 52건 → 20건, 조각 일치 행 32건
  - 축 4 재판정: 4.1 판정 불가 60칸 → 28칸. 정답 세트 10건 일치 90/100 → 91/100(문서 2의 4.1이 맞게 바뀜)
  - 조각 일치 근거 59개 검토 CSV: `signal-data/exports/review/fee_fragment_evidence__20261125_v2.csv`(S3에도 있음). 근처(앞뒤 250자)에 모델이 답한 첫 클래스 총보수가 없는 근거 10개는 사람이 확인해야 함(클래스 이름 인용, 수익률 표의 펀드 이름 등)
- 검증: `uv run ruff check .`, `ruff format --check` 통과. `uv run pytest` 221개 통과, 30개 생략(DB 연결이 필요한 테스트)

## 2026-11-25 — fund_key 묶음 매칭과 대표 위험등급 적재 (이슈 #96)

- 기준: `docs/matching-rules.md`(클래스 표기만 제거, 호수·모자 보존), `docs/data-model.md` 「상품과 법인」(대표 등급: 표지 등급, 충돌 시 고르지 않음, 외국 엄브렐러 제외), 11월 24일 PM 결정(표지 등급 적재는 fund_key 단계 뒤)
- 바꾼 것
  - `matching/fund_key.py`: 묶음 규칙(순수 함수). 키 = (DART 운용사 corp_code, 정규화한 펀드명). 이름 끝의 클래스 표기(종류A, Class A, A형, C-e형)만 떼고 「제N호」는 「N호」로 통일. 호수 숫자·모/자·유형 괄호·(H)/(UH)는 이름에 남김. 대표 등급은 묶음 안 표지 등급이 모두 같을 때만 값을 내고, 다르거나 표지에 복수 등급이면 고르지 않음(CONFLICT), 하위펀드별 등급 안내가 있으면 FOREIGN_UMBRELLA
  - `matching/fund_group.py`: 실행 CLI. EXTRACT 실행 행(`match-...`)을 만들고 `staging.distributor`(운용사), `staging.fund_group`, `staging.match_failure`에 적재한 뒤 적재 검증. `--verify-only` 지원. fund_key는 `FGnnnnnn`로 한 번 발급하면 유지. 다시 돌리면 같은 (운용사, 묶음 키)는 fund_key·이름·created_run_id를 두고 대표 등급 3칼럼과 `grouping_evidence.risk_grade_status`만 갱신
  - 표지 등급 입력은 PR #94의 CSV(`--grades-csv`). 문서 번호·접수번호가 DB와 다르면 중단
  - 테스트 `tests/matching/`: 규칙 10개(DB 없음), DB 2개(`TEST_DATABASE_URL`)
- 바꾸지 않은 것
  - `staging.product`, `document_product`: 만들지 않음. DART 표지에서 클래스별 코드·이름을 확정할 수 없고 `etf_confidence`가 NOT NULL이라 값을 지어내야 함. 금투협·공공데이터포털 마스터 적재 때 만듦
  - `CLASS_GRADE_MISMATCH`: 클래스 등급이 없어 기록하지 않음
  - `raw.document`(`corp_code`·`distributor_id` 칼럼은 NULL 그대로). 운용사는 `source_record_payload`의 corp_code를 씀
  - sp-93 파서와 CSV
- 실측(2026-11-25, 복사 DB, 투자설명서 504건)
  - fund_group 489개(문서 1건 474개, 2건 15개). 대표 등급 있음 478(1등급 102, 2등급 176, 3등급 59, 4등급 68, 5등급 48, 6등급 25), 외국 엄브렐러 제외 11. 등급 충돌 0, NORMALIZE_FAILED 0, match_failure 0행
  - distributor 47행(운용사 38, 미상 9). 표지 없는 문서 1건은 같은 묶음의 다른 문서 등급으로 채워짐
  - 다시 실행: 새 fund_group 0, fund_key 변화 없음
- 검증: `ruff check`, `ruff format --check` 통과. PostgreSQL 16 빈 DB로 `uv run pytest` 254개 통과, 1개 생략(DB 없이는 223개 통과, 32개 생략)
- Codex 리뷰 반영: 입력에서 빠진 기존 fund_group이 있으면 실행 실패(자동 삭제 없음), 등급 CSV의 중복·추가·누락 행과 1~6 밖 등급 거부, 같은 corp_code의 distributor 중복 시 중단과 기존 묶음 중복 검사를 (corp_code, group_key) 기준으로, NORMALIZE_FAILED 검증은 미해결·수동확인중·보류 행만 인정. 테스트 12개 추가, 복사 DB 재실행 결과 동일(fund_group 489, 등급 478, fund_key 변화 없음)

## 2026-11-24 — 목차를 읽지 못한 투자설명서 16건의 절 분할 (#75)

- 기준: 이슈 #75. prep-8 추출 500건 중 본문 「제N부」 표제는 찾았는데 목차 부·절이 0건이라 절이 표지·요약 2개만 나온 16건(prep-7도 같음)
- 원인(11월 24일 prep-8 `text.txt` 확인)
  - 4건(신영자산운용, 20260903000002·20260910000140·20260923000017·20260923000022): 목차가 두 단이라 한 줄에 두 부가 섞임(「제 1 부. 모집 … 제 3 부. 집합투자기구의 재무 …」). 줄 시작 「제N부」가 제1·2부뿐이어서 오름차순 묶음 3개 이상 조건을 채우지 못함
  - 12건(삼성자산운용 1건, 아이엠에셋자산운용 5건, 마이다스에셋자산운용 6건): 추출 텍스트에 목차 글 자체가 없음. 두 단 목차 처리로는 고쳐지지 않음
- 바꾼 것
  - `parsing/dart_sections.py`
    - 목차 묶음이 없는 문서만: 두 단 목차를 단별로 나눠 왼쪽 단, 오른쪽 단 순으로 읽음(`column_toc`). 이 경우 요약정보 끝은 보통 목차 문서처럼 목차 쪽 시작
    - 두 단 목차도 없으면 표준 절 목록(`STANDARD_TOC`, prep-8 목차 483건에서 부마다 가장 많이 나온 목록)으로 본문 절을 찾음. 찾은 절만 내고(`in_toc` false), `toc_part_count`·`toc_section_count`는 0으로 둠
    - 따옴표로 시작하는 줄을 절 시작으로 받지 않음. 20260916000146 제2부 11절이 「“11. 매입, 환매, …”에서 상세하게 설명되어 있습니다.」 줄에서 시작하던 문제
  - `parsing/extract.py`: 파서 버전 prep-9
  - `loading/load_checks.py`: C7 「목차 부 0건인데 본문 부 있음」 추가. 해당 문서가 있으면 WARN으로 접수번호를 보여 주고 실패로 세지 않음
  - 테스트: 두 단 목차, 목차 글 없는 문서(따옴표 안내 문장 포함) 합성 시험 2개. 둘 다 수정 전 코드에서 실패 확인
- 바꾸지 않은 것
  - 목차를 읽은 문서의 처리. prep-8 `text.txt`를 다시 나눠 16건 밖 485건(구조 없음 2건 포함)의 절 번호·제목·시작·끝이 prep-8 `structure.json`과 모두 같음(차이 0건). 같은 방법으로 수정 전 코드도 485건 모두 같음을 확인
  - `structure_status` 값과 DB 스키마(경고는 `load_checks`로만 냄)
  - `signal-data/derived/`의 prep-8 결과(prep-9는 새 폴더에 따로 씀)
- 실측(11월 24일, prep-8 `text.txt` 재분할): 16건 모두 제2부 1~14절을 찾음. 절 수(표지·요약 포함) 2개 → 31~38개. 목차 없이 절을 찾은 문서(C7 경고 대상)는 16건 → 12건. 20260910000140 제3부 1~3절은 본문이 「신규 설정되는 투자신탁으로 해당사항이 없습니다」뿐이라 경계 실패로 남음
- prep-9 전체 재처리(11월 24일, 로컬 DB. 재적재 전 DB는 `signal_prep8`로 복사해 둠)
  - PDF 추출: 502건 모두 EXTRACT_OK, 「제N부」 미검출 2건(prep-8과 같음), 절 적중 16,176/16,220
  - `local_load --force` 적재: 절 17,254개 → 17,791개. `load_checks` 모두 통과, C7 경고 12건
  - LLM 추출(Nova 2 Lite, 문서 504건): 입력이 prep-8과 같은 필드는 prep-8 응답을 재사용하고 바뀐 필드만 다시 호출(11월 24일 PM 결정). 근거: 전부 새로 호출해 보니 입력이 같은 수수료 필드 56건이 OK에서 근거 위치 확인 실패(EVIDENCE_NOT_LOCATED)로 바뀜. temperature 0에서도 응답이 호출마다 달라서, 전부 다시 호출하면 절 분할 효과와 응답 차이가 섞임
    - 재사용 1,773건, 호출 184건, 0.81달러, 적재 검증 위반 0. 실패 46건 → 57건(수수료 40 → 52)
    - 입력이 같은데 재사용하지 못한 OK 16건은 절이 새로 발급돼 이전 응답의 근거 위치를 다시 찾지 못해 재호출됨
    - 비교용으로 먼저 돌린 전부 새로 호출한 실행(8.40달러, 실패 105건)은 `runs/`와 S3에만 남기고 DB에서는 지움
  - 축 4 판정 불가(504건×10항목): 222칸 → 108칸. 나1·3.1·3.2·3.3 21 → 5, 나2 23 → 6, 4.2 25 → 10, 4.3 20 → 4, 4.1 62 → 60
  - 정답 세트 10건(`answer-set/axis4-v0`) 일치: 99/100 → 90/100. 불일치 10칸 중 8칸은 문서 1(20260910000140)이 정답 세트를 만들 때 절이 없어 「판정 불가」로 적은 칸인데, 이제 절을 찾아 코드가 「있음」으로 판정함(정답 세트 메모에도 PDF에서 내용을 확인했다고 적혀 있음). 나머지는 문서 2의 3.3(기존)과 문서 2의 4.1(위 재호출 16건 중 하나로, 다시 호출한 수수료 응답이 근거 위치 확인 실패)
  - S3(`signal-data` 버킷): `derived/`의 prep-9 결과 1,002개, `runs/`의 이날 실행 5개, `exports/runs/`의 축 4 내보내기 2개를 새로 올림. 기존 객체는 바꾸지 않음
- Codex 리뷰 반영(11월 25일): 표준 절 목록 경로(`_standard_start`)는 후보가 하나일 때만 절 시작으로 받음. 후보는 제목 뒤에 다른 말이 3글자 넘게 붙지 않은 「N. 제목」 줄이고, 없으면 제목이 비슷한 짧은 「N.」 줄. 같은 부 안에 후보가 둘 이상이면(표·목록에 같은 제목이 다시 나옴) 경계를 정하지 않음. 「N. 제목을 참조하시길 바랍니다」 같은 안내 문장은 후보가 아님. 목차 글 없는 12건의 절 393개와 나머지 485건의 결과는 바뀌지 않음(prep-9 추출 결과 그대로 유효). 회귀 테스트 1개(수정 전 코드에서 실패 확인)
- 검증: `uv run ruff check .`, `ruff format --check` 통과. 빈 PostgreSQL 16 DB로 `uv run pytest` 245개 중 244개 통과, 1개 생략. Codex 리뷰 반영 뒤 DB 없이 218개 통과, 30개 생략

## 2026-11-24 — 투자설명서 표지 위험등급 추출(이슈 #93)

- 기준: `docs/data-model.md` 「`risk_grade`」(대표 등급 출처는 간이투자설명서 표제, 없으면 투자설명서 표지. 충돌 시 임의 선택 금지)
- 출처 확인(11월 24일): 공공데이터포털 펀드상품기본정보 응답 필드 8개(`asoStdCd`, `basDt`, `ctg`, `fndNm`, `fndTp`, `prdClsfCd`, `setpDt`, `srtnCd`)에 위험등급 없음(API 실호출). 금투협 수시공시는 목록 응답에 없고 첨부 PDF에만 있음. 그래서 이미 수집한 DART 투자설명서 표지를 출처로 씀(11월 24일 PM 결정)
- 바꾼 것
  - `parsing/risk_grade.py`: 표지 HTML에서 「n등급[명칭]」·「n등급(명칭)」을 읽는 `cover_grade`와 문서 단위 CSV를 내는 실행 명령. 서로 다른 등급이 둘 이상이면 MULTIPLE_GRADES, 「하위펀드별 위험등급」이면 UMBRELLA_SUBFUND_GRADES, 표지가 없으면 NO_COVER, 표기가 없으면 NO_GRADE_TEXT
  - 테스트 7개(`tests/parsing/test_risk_grade.py`)
- 바꾸지 않은 것
  - DB 스키마와 `staging.fund_group`. 대표 등급 칼럼은 펀드 묶음(`fund_key`)을 만드는 매칭 단계가 아직 없어 채우지 않음. 우선 문서 단위 파일로 냄(11월 24일 PM 결정)
- 실측(11월 24일, 로컬 DB 투자설명서 504건): 등급 있음 492건(1등급 106, 2등급 180, 3등급 62, 4등급 70, 5등급 48, 6등급 26), 결측 12건(외국 엄브렐러 하위펀드별 등급 11, 표지 없음 1), 서로 다른 등급이 둘 이상인 표지 0건. 괄호 표기로 읽은 11건은 원문과 대조해 모두 맞음. 출력 `signal-data/exports/risk_grade/prospectus_cover__20261124.csv`
- 검증: `uv run ruff check .`, `ruff format --check` 통과. `uv run pytest` 220개 통과, 30개 생략(DB 연결이 필요한 테스트)

## 2026-11-20 — 마이그레이션을 Flyway로 전환 (#87)

- 바꾼 것
  - 직접 만든 `db/apply.py`와 `tests/test_apply.py`를 지우고 Flyway(OSS 13.13.0)로 바꿈. 같은 일을 하는 표준 도구가 있고 직접 만든 정규식 검사에 결함(문자열 안 `--` 놓침, CASE `END` 오탐)이 있어서 바꿈. 학습용 프로젝트라 현업 도구 경험도 덧붙는 이유(데이터 엔지니어링·인프라(주영))
  - `flyway.toml` 추가: 마이그레이션 위치 `db/migrations`, 이름 규칙 검사, 환경 `local`·`rds`. 계정·비밀번호는 환경 변수로 받음
  - `db/migrations/001_erd_v2_2.sql` → `V1__erd_v2_2.sql`(Flyway 이름 규칙). 내용은 그대로
  - CI `test` 작업에 Flyway Docker(`redgate/flyway:13.13.0`)로 `migrate` 2회·`validate`·`info` 단계 추가
  - 마이그레이션 린터 Squawk 2.73.0 추가: `.squawk.toml`(파일마다 트랜잭션 가정, PostgreSQL 16, 물리 결정과 부딪히는 규칙 2개 제외), pre-commit 훅, CI `check` 작업에서 이 PR이 추가·수정한 마이그레이션 파일만 검사. Flyway가 막지 않는 파일 안 `COMMIT`을 막기 위함
  - `docs/data-model.md` 운영 규칙과 데이터 이전 절차를 Flyway 기준으로, `tests/test_ddl_tables.py` 파일 경로, `load_checks.py` 주석
- 바꾸지 않은 것: DDL 내용, DB 테스트가 마이그레이션 파일을 직접 적용하는 방식(`test_load_db.py`, `test_llm_run.py`), `.gitattributes`
- 확인: PostgreSQL 16 컨테이너에서 `migrate` 2회(두 번째 적용 0건, 표 17개), 파일을 고치면 `validate`·`migrate`가 checksum mismatch로 멈춤, 문자열 안 `--`는 그대로 들어감, DB 소유자가 아닌 계정은 `permission denied for database`. 파일 안 `COMMIT`은 Flyway가 막지 않아 앞 문장이 남음. Docker 이미지로도 같은 결과. Squawk: 문자열 `'a--b'` 뒤 `commit`을 잡고, 문자열·주석 안 `commit`, 여러 줄 CASE의 `END`, PL/pgSQL 본문은 잡지 않음. `set local` 시간 제한을 둔 파일은 통과하고 Flyway로도 적용됨

## 2026-11-19 — 축 4(고지 충실도) 판정 구현(이슈 #90)

- 기준: `docs/scoring-and-population.md` 「점검표 v0 판정 대상」
- 바꾼 것
  - `src/signal_pipeline/scoring/`: 판정 함수(`axis4_rules.py`), 입력 조회(`axis4_inputs.py`), 지표 등록·score 적재·검증(`axis4_store.py`), 실행 명령(`axis4_run.py`), CSV 내보내기(`axis4_export.py`), 키워드 파일(`keywords/axis4_v1.json`)
  - 지표 10개 `disclosure_item_<항목>:v1`(DRAFT). 키워드 v0으로 로컬 실행을 한 뒤 PR 리뷰로 키워드를 바꿔서 v1로 올림. 키워드 파일 경로와 sha256을 정의 해시에 넣어, 키워드가 바뀌면 새 지표 버전 없이는 실행을 거부함
  - `docs/scoring-and-population.md`: 3.2·3.3 기준, ETF 판정 기준, 4.1 13절 부재 처리, 표지 대체 규칙(11월 18일 PM 결정)
  - `tests/scoring/`: 판정 함수, 실행 통합(TEST_DATABASE_URL 필요), 키워드 회귀 테스트
- 바꾸지 않은 것
  - DB 마이그레이션 없음. 지표 정의는 실행 시작 때 코드가 등록함
  - SCORE DAG 편입은 하지 않음. 축 4 실행이 자기 SCORE 실행을 따로 만듦(Week 7 DAG 작성 때 데이터 엔지니어링·인프라(주영)가 연결)
- PR #91 CodeRabbit 리뷰 반영: 나1·4.3 본문 규칙은 「~하며, 자세한 내용은 규약을 참고」처럼 실제 내용 절과 참조 절이 한 문장이면 있음, 나2는 핵심 위험 문구가 빈 목록이면 원금손실 고지 상태와 상관없이 없음, run.json에 상위 실행 기록, 실행 생성·정상 마감 실패도 FAILED 마감, 키워드 v1(3.2 「투자해 N등급입니다」, 3.3 뜻·판매회사 주의 문구에 등급 문맥 요구). 504건 판정 변화 0건
- 실측(로컬 DB 투자설명서 504건, 키워드 v1): score 5,040행 적재, 적재 검증 통과. 확정 정답 세트 10건과 일치 99/100칸. 불일치는 문서 2의 3.3 한 칸(제2부 10절 추출 텍스트에서 등급표 라벨이 빠진 입력 문제)

## 2026-11-15 — 마이그레이션 이력 표 리뷰 반영 (#87)

- 바꾼 것
  - `db/apply.py`: 적용할 파일에 트랜잭션 제어 문장(줄 처음이나 `;` 뒤의 BEGIN·START TRANSACTION·COMMIT·END·ABORT·ROLLBACK·SAVEPOINT·RELEASE, 주석 제외)이 있으면 적용 전에 멈춤. `--adopt-existing <마지막 파일 이름>`으로 그 파일까지만 등록하고 뒤 파일은 적용. `--status`에 `out_of_order` 상태. 권한 오류에 DB 소유자 계정 안내를 붙임. 락 해제 오류가 원래 실패 원인을 가리지 않게 함
  - 테스트: `tests/test_apply.py`에 8개 추가(트랜잭션 제어 5, 주석 허용, `main()` 등록 경로, DB 소유자가 아닌 계정). 실제 마이그레이션 표 수는 파일의 `create table` 수와 비교
  - `docs/data-model.md` 운영 규칙: 실행 계정은 DB 소유자(`signal_owner`), 복원도 같은 계정, 대상은 빈 DB, 실행 위치(로컬에서 Session Manager 포트 전달, `sslmode=require`), 덤프 파일은 임시 경로·S3 `backups/`에 두지 않음, 비밀번호는 `PGPASSWORD`·`~/.pgpass`, 도구 주 버전, 세 스키마 모든 표 행 수 확인
  - `.gitattributes`: `db/migrations/*.sql`은 LF로 체크아웃(sha256이 줄바꿈에 따라 달라지지 않게)
- 바꾸지 않은 것: `db/migrations/001_erd_v2_2.sql`, CI 건너뜀 검사(#88 리뷰 의견, 나중에 별도)
- 확인: PostgreSQL 16 컨테이너에서 전체 139개 통과. `public` CREATE 권한만 받은 계정은 `permission denied for database`로 멈춤

## 2026-11-15 — LLM 추출 실행 마감·검증 보강(PR #79 리뷰 반영)

- 기준: PR #79 데이터 엔지니어링·인프라(주영) 리뷰(11월 14일)
- 바꾼 것
  - `extraction/run.py`
    - 상태를 정하기 전에 `verify_run`을 돌려 위반이 있으면 FAILED로 닫음
    - 재사용할 이전 `response.json`이 없거나 바이트 sha256이 `response_sha256`과 다르면 다시 호출하고, 그 수를 요약·`run.json`의 `prior_missing`에 남김(0이 아니면 표준 오류에 경고)
    - 입력 절이 있는 필드가 0건이면 FAILED로 닫음(파서 버전을 올린 뒤 DB 재적재 전에 돌린 경우)
    - 예외·Ctrl-C면 대기 중인 문서를 취소하고 FAILED로 닫은 뒤 예외를 다시 올림. 마감 UPDATE는 `status = 'RUNNING'`인 행만 바꿈
    - 문서 결과를 끝난 순서로 받음. 제출 순서로 기다리면 뒤 문서에서 난 중단을 앞 문서가 남은 필드를 다 호출할 때까지 알아채지 못함(dev 병합 뒤 테스트 10번 중 6번 실패로 발견)
    - `--budget-usd` 필수(`--dry-run` 제외, 11월 15일 PM 결정). DB 환경 변수를 `DATABASE_URL`로, 데이터 루트 인자를 생략하면 `RAW_ROOT`를 씀
    - `config_manifest`에서 `data_root` 절대경로를 뺌(장비마다 `config_sha256`이 달라지고 홈 경로가 DB에 남음)
  - `write_new`를 `extraction/store.py`에서 `common/storage.py`로 옮김(S3 전환 때 바꿀 곳을 한곳으로)
  - `extraction/inputs.py`: 입력 조회를 `document_type = '투자설명서'`와 제2부 10·11·13절로 좁힘. 절 번호는 `FIELD_SOURCES`에서 뽑음
  - `loading/load_checks.py`: C2의 실행 선택과 R12의 상태 검사를 `file_extraction`을 쓴 실행(절 추출 실행)으로 좁힘. LLM 추출 실행도 `run_kind` EXTRACT라 FAILED 실행 하나로 R12가 실패하던 문제
  - `docs/architecture.md`: LLM 추출 위치를 SCORE DAG 작업 1로 기록(11월 15일 PM 결정), 2-2에 LLM 추출 실행과 `baseline_date` 차이 추가, 3-3 전환 범위에 LLM 추출의 로컬 읽기 추가, 8절 해당 미결 삭제
  - `docs/io-schema.md`: 실패 예시의 `field_name`을 `key_risk_phrases`로 고침
  - CodeRabbit 검토 반영(11월 15일)
    - `align._other_fee_item`: 수수료 토큰 근접 일치에서 끼어든 항목 이름의 공백을 지우고 비교함(「운용 보수」도 다른 항목으로 봄)
    - `convert._locate`: 공백 제거 일치에서 숫자가 다른 첫 일치를 버린 뒤 포기하지 않고, 숫자가 같은 다음 일치를 씀
    - `run.py`: `pipeline_run` 행을 만든 뒤의 처리(`excluded_etf.json` 쓰기, 요약 생성 포함)가 실패해도 FAILED로 닫음. 중단 때 이미 돌고 있는 문서도 남은 필드의 새 호출을 멈춤
- 바꾸지 않은 것
  - LLM 추출을 SCORE 실행으로 바꾸는 코드(`run_kind`, `--upstream-run-id`, `baseline_date` 상속)와 `data-model.md` 「실행 적재 검증」의 `llm_field_extraction` 소속: Week 7 DAG 작성 때
  - ETF 환매 조건 처리: 코드 변경 없음. 판별 기준과 `excluded_etf.json`은 PR #77 `io-schema.md`에 기록(11월 15일 PM 결정)
  - DB 스키마, 프롬프트
  - 11월 7일 504건 실행 결과: 위치 찾기 규칙이 바뀌었지만 다시 변환하지 않음. 다음 실행에서 저장된 응답을 재사용해 새 규칙으로 변환됨
- 검증: 빈 PostgreSQL 16 DB로 `uv run pytest` 243개 중 242개 통과, 1개 생략. 추가한 회귀 테스트 11개(CodeRabbit 검토분 4개 포함, 4개 모두 수정 전 코드에서 실패 확인)(바뀐 이전 응답 재호출, 이전 응답 파일 없음 집계, 입력 절 0건 FAILED, 적재 검증 위반 FAILED, Ctrl-C 중단, 입력 범위, `load_checks` R12). `ruff check`, `ruff format --check` 통과

## 2026-11-14 — 마이그레이션 이력 표와 DB 데이터 이전 절차 (#87)

- 바꾼 것
  - `db/apply.py`: 이력 표 `public.schema_migrations`(파일 이름, sha256, 적용 시각). 이력에 없는 파일만 파일별 트랜잭션으로 적용하고 같은 트랜잭션에서 이력을 남김. 적용한 파일의 sha256이 바뀌었거나, 이력의 파일이 없거나, 새 파일이 마지막 적용 파일보다 앞서면 멈춤. 이력 표 없이 만든 DB는 멈추고 `--adopt-existing`으로만 등록. `--status`, 동시 실행 방지(advisory lock)
  - 테스트: `tests/test_apply.py` 11개(TEST_DATABASE_URL 필요)
  - `docs/data-model.md` 운영 규칙: `apply.py` 설명, 다른 DB로 데이터 옮기기(`apply.py`로 표 생성 → `pg_dump --data-only` → `pg_restore --data-only --single-transaction` → 행 수·내용 md5 비교). `docs/architecture.md` 8절 미결 「마이그레이션 이력 표」 행 삭제
- 바꾸지 않은 것: `db/migrations/001_erd_v2_2.sql`, 적재(`local_load.py`)·점검(`load_checks.py`)
- 확인: PostgreSQL 16 컨테이너에서 전체 131개 통과. prep-8 결과(문서 515, 원본 1,902, 추출 513, 절 17,657행)를 위 절차로 슈퍼유저가 아닌 DB 소유자 계정 DB로 옮겨 `local_load.table_checksums` 일치, identity 시퀀스 10개 원본과 같음, `load_checks` 모두 통과. 자기 참조 표에 자식 행을 부모보다 먼저 COPY해도 슈퍼유저가 아닌 계정에서 통과
## 2026-11-10 — 아키텍처 v2 그림에 대시보드 연결 경로 추가

- 바꾼 것
  - `docs/images/architecture-v2.drawio`: Scoring → S3 `exports/` 내보내기 선, Streamlit Community Cloud(AWS 밖), 대시보드 전용 IAM 사용자(`exports/*` 읽기만)와 키 전달 선, 열람자, 대시보드 코드 저장소 → Streamlit 배포 선 추가. IAM 관련 선을 빨간 점선으로 통일. S3 버킷을 게이트웨이 엔드포인트 아래로 옮겨 Region 안에 있음을 분명히 함. Budgets·CloudWatch 아이콘 위치 이동
  - `docs/images/architecture-v2.drawio`: SSM Parameter Store 선을 Bedrock이 아니라 EC2로 향하게 고침(EC2가 비밀값을 읽어 환경 변수로 씀, `docs/architecture.md` 2절). 이름도 「(API Key)」에서 「(Secrets)」로 바꿈(Bedrock 키와 DB 비밀번호를 함께 보관)
  - `docs/images/architecture-v2.drawio`: IAM 선 3개(Session Manager, 대시보드 접근 키, GitHub OIDC)의 색을 화면 모드에 따라 바뀌는 값(밝은 화면 검정, 어두운 화면 빨강)에서 빨강으로 고정(11월 15일, 리뷰 반영). App Deploy 화살촉을 Streamlit 이름표 아래로 옮기고, 「열람」 이름표를 선 위로 올림
  - `docs/images/architecture-v2.png`: 원본에서 2배 크기로 다시 내보냄
  - `docs/architecture.md` 1절: 대시보드 연결 설명 추가. 빨간 점선이 가리키는 선 3개를 적고, 그림의 대시보드 코드 저장소는 위치를 정한 것이 아니라고 적음
  - `docs/architecture.md` 8절: 대시보드 앱 코드를 둘 저장소(signal-pipeline 안 폴더 또는 별도 저장소)를 미결로 추가
- 바꾸지 않은 것: `docs/architecture.md` 2절 이후 본문, signal-infra `docs/storage-design.md`(3.9절 결정은 미결 그대로)
- 확인: draw.io 명령줄로 PNG를 내보내 그림 확인. 원본에 계정 번호·ARN·IP·키 문자열 없음(12자리 숫자는 도형 좌표값)

## 2026-11-08 — 아키텍처 v2 그림 추가 (#81)

- 바꾼 것
  - `docs/images/architecture-v2.drawio`(원본)와 `architecture-v2.png`(2배 크기로 내보냄)를 추가함. 원본을 넣은 SVG는 1.19MB로 1MB 차단에 걸려 PNG로 둠
  - `docs/architecture.md` 1절 그림을 v2로 바꾸고 10월 22일 초안은 링크로 남김
- 바꾸지 않은 것: `docs/images/architecture.drawio.svg`(10월 22일 초안), `docs/architecture.md` 2절 이후 본문
- 확인: draw.io 명령줄로 PNG를 다시 내보내 원본과 같은 그림인지 확인. 원본에 계정 번호·IP·키 문자열 없음

## 2026-11-06 — LLM 추출 필드별 value 구조 초안 (#76)

- 기준: `docs/io-schema.md` 미결(필드별 value 구조, 원래 기한 11월 5일), 11월 6일 PM 결정(PM 초안, 데이터 엔지니어링·인프라(주영) 검토)
- 바꾼 것: `docs/io-schema.md` 「필드별 `value` 구조 (초안)」 절 신설(4개 필드의 value 키, 필드별 상태 규칙, `key_risk_phrases` 원소와 근거의 순서 대응, 원소가 모두 지워지면 `NOT_FOUND`, 환매 조건 `field_name`은 `redemption_terms` 제안). 미결 표에서 근거 대응·모두 지워질 때 상태 2행 삭제, value 구조 행을 검토 행으로 바꿈
- 재사용 규칙(11월 6일 PM 결정): 재호출 생략 조건을 `result_status = OK`에서 OK·UNDETERMINED·NOT_APPLICABLE로 넓힘(`docs/io-schema.md` 「결측 표기」, `docs/storage-and-failure-rules.md` 「LLM 호출 저장」). ETF 환매 조건은 추출 행을 만들지 않고 점검표 4.2를 상품 유형으로 「적용 대상 아님」 처리(`docs/scoring-and-population.md`). `llm_field_extraction`의 모델·프롬프트·입력 해시가 NOT NULL이라 호출 없는 행을 두지 않음
- 바꾸지 않은 것: 공통 계약 envelope·상태값, DDL. `fee_structure` 키는 실제 수수료 표(20260918000497) 형태를 보고 정함(클래스가 많고 「이내」 상한 표기, 표 밖 적용 조건)

## 2026-11-06 — 기본 로컬 DB(`signal`)를 prep-8 절 분할 결과로 전환

- 기준: Notion 「기본 로컬 DB(signal)를 prep-8 절 분할 결과로 전환」 티켓. PR #61 병합(11월 6일) 뒤 남은 일
- 바꾼 것(로컬 DB만, 코드·DDL 변경 없음)
  - `signal`을 지우고 새로 만든 뒤 `db/apply.py`로 `001_erd_v2_2.sql`을 적용함. 기존 `signal`은 PR #71 이전 DDL이라 `raw_object_file_role_check`에 `viewer_tree`가 없어 적재가 거부됨. `apply.py`는 `IF NOT EXISTS`라 이미 있는 제약을 바꾸지 않음(이 파일 10월 31일 #68 기록의 재적용 한계). 새로 만든 뒤 스키마는 `signal_prep8`과 같음(`pg_dump -s` 비교)
  - `local_load`를 `--force` 없이 두 번 실행. 입력은 `signal-data/runs/extract-20261031T113016Z-9999/`(10월 31일 prep-8 전체 추출)와 같은 `signal-data`의 `raw/`·`derived/`, 코드는 `dev`(PR #61 병합 시점). 건너뜀 2건(20260921000061, 20260922000056: 본문 PDF 없음)은 prep-7 적재 때와 같음
  - 다시 만들 때 명령: `DATABASE_URL=… uv run python -m signal_pipeline.loading.local_load ../signal-data --parser-version pdfplumber-0.11_prep-8 --run-id extract-20261031T113016Z-9999 --checksum`. `--run-id`를 빼면 그 파서 버전의 마지막 전체 실행을 고르므로 다음 추출 뒤에는 다른 입력이 됨
  - 전환 전 `signal`(prep-7)은 `signal_prep7` DB로 복원해 둠(`pg_dump` 백업에서 복원, section 17,251행)
- 바꾸지 않은 것: `src/`·`db/migrations/`
- 시험용 DB `signal_prep8`(10월 31일 PR #61 브랜치 적재본) 삭제(11월 6일 PM 결정). 삭제 직전 `signal`과 section·raw_object 행 수·md5가 같음을 다시 확인함
- 검증(11월 6일)
  - 표별 행 수와 내용 md5(`local_load --checksum`): pipeline_run 1 `67c4c4ac4b4eaeaca18df4c794e3ca77`, document 504 `588f650ae8fe030bd11f2ce0cb16a137`, raw_object 1,858 `39295d9cc64ffbf61a470a195046eb2b`, file_extraction 502 `a7a901194bceb821f04cad4b53491e7c`, section 17,254 `4bc5e645af1b166e772484dba79c2eac`. 두 번 적재 출력(행 수·md5·건너뜀)이 시간 줄 빼고 같음
  - 별도 DB에서 다시 만든 결과와 대조: 10월 31일 PR #61 브랜치로 따로 적재한 `signal_prep8`과 표 5개 행 수·md5가 모두 같음
  - `load_checks` 24개 항목 통과(원본 SHA-256 1,858건, `text.txt` 구간 대조 17,213절 불일치 0, 경계 실패 41절 모두 범위·본문 NULL)
  - 외래 키 32개 고아 0, 시퀀스 값 = 각 표 최대 ID, section·file_extraction 파서 버전은 prep-8뿐
  - prep-7 대비(원본 키 + 부 + 절 번호로 맞춤): 두 버전 모두 찾은 절 15,693개의 시작 위치 이동 0, prep-7에서 찾고 prep-8에서 못 찾은 절 0, 새로 찾은 절 439개(+ 20260910000245의 새 행 3개). 경계 실패 480 → 41(제1부 5, 제2부 2, 제4부 21, 제5부 13)
  - LLM 추출·점검표 입력 절을 찾은 문서 수: 제2부 10절 483 → 483, 11절 435 → 482, 13절 483 → 483, 제5부 2절 396 → 484. 줄어든 절 없음
  - 절 길이가 500자·20% 넘게 줄어든 절 196개: 189개는 잘린 끝부분에서 prep-8이 새로 찾은 절이 시작됨(앞 절이 다음 절 본문을 포함하던 것이 분리됨). 1개(20260910000245 제2부 14절)는 바로 뒤 새로 찾은 제3부 1절. 6개는 부·절 번호가 없는 표지·요약 행이라 비교 키가 겹쳐 생긴 것으로 실제 값은 두 버전이 같음
- 하류 영향: `section_id`는 다시 적재할 때마다 새로 발급됨(`TRUNCATE … RESTART IDENTITY`). 전환 시점에 `section_id`를 참조하는 산출물은 없음(`llm_field_extraction`·`score` 등 하류 표 모두 0행, LLM 호출 기록 없음)
- 한계
  - 재현은 `signal-data`의 `raw/`(목록 응답 포함)·`derived/` prep-8 폴더가 그대로일 때만 보장됨. 다음 수집이 목록 응답을 바꾸면 같은 `--run-id`로도 document 행이 달라질 수 있음. 입력 폴더 스냅숏은 따로 보관하지 않음(전환 전후 DB는 `signal_prep7`·`signal_prep8`로 보관)
  - 20260910000245는 prep-8에서 `section_seq` 12개가 밀리고 제4부 4~6절이 제5부로 다시 분류됨
- 남은 것
  - LLM 추출 모듈(PM(대현)): 절을 `section_seq`·`section_id`가 아니라 원본 키 + 부 + 절 번호로 고르고, 재사용 때 이전 `response.json`을 이번 입력으로 다시 변환하는 규칙([3단계 입출력 Schema 설계 입력](docs/io-schema.md) 「재사용한 결과」)을 구현·검증함. 이번 전환에서는 검증하지 않음(모듈 없음)
  - `signal_prep7` 삭제: LLM 추출 결과 비교가 끝난 뒤(PM(대현))

## 2026-11-04 — 추출 필드·점검표 v0 확정 내용 반영 (#73)

- 기준: Notion 「투자설명서에서 추출할 6개 필드 확정」(11월 3일 정리, 11월 4일 확정), 「설명의무 누락 검출 점검표 v0 확정」(11월 4일 확정), 금소법 시행령 원문(국가법령정보센터, 2023-11-02 시행본)
- 바꾼 것
  - `docs/io-schema.md`: 「추출 필드 목록」 절 신설(AI 추출 4개 `fee_structure`·`principal_loss_notice`·`key_risk_phrases`·환매 조건, 규칙 추출 2개, 제외 2개, 두 필드 경계, 단위). 「변환·검증 순서」에 6단계 문서 단위 중복 제거 추가. 미결에서 필드 목록 행을 지우고 `value` 구조·빈 목록 상태 행 추가
  - `docs/scoring-and-population.md`: 「점검표 v0 판정 대상」 절 신설(10항목, 근거 조문, 출처 절, 판정 입력). 대리 점검 근거에 시행령 14조① 단서 추가. 해지(4.3)·예금자보호(11.2) 판정 대상, 민원처리·분쟁조정(11.1) 대리판정 불가, 청약철회 NOT_APPLICABLE
  - `docs/schema.dbml`, `docs/schema-catalog.md`, `docs/data-model.md`: 「6필드 이름 10월 5일 확정 전/확정」 문구를 11월 4일 확정으로 고침
- 바꾸지 않은 것: 표 구조(`llm_field_extraction.field_name`은 값이라 그대로), LLM 추출 JSON 공통 계약의 envelope·상태값, 「LLM 6필드 추출 결과」처럼 표 내용을 가리키는 이름
- 검증: 4.3·11.1·11.2 건수는 prep-7·prep-8 추출 텍스트 501건(두 버전 본문 텍스트 동일)에서 셈(해지 조항 제목 499, 「민원」 5·「분쟁조정」 0, 문서 앞부분 「예금자보호」 501). `dbml2sql`로 표 17개 생성 확인, `git diff --check` 통과

## 2026-10-31 — 본문 부 표제가 목차 부 제목의 앞부분이면 표제로 받음 (#60)

- 기준: PR #61 CodeRabbit 리뷰(10월 31일)
- 바꾼 것: `dart_sections.py` `_is_heading`. 목차 「제2부 발행인에 관한 사항」, 본문 「제2부 발행인」처럼 본문 부 제목이 목차 부 제목의 앞부분(3글자 이상, `PART_PREFIX_MIN`)이면 표제로 받음. 지금까지는 앞 4글자 포함·유사도 0.6 둘 다 못 넘어 표제가 빠지고, 본문 부 표제가 둘만 남으면 `SectionSplitError`가 났음
- 바꾸지 않은 것: 파서 버전(prep-8). prep-7 텍스트 501개에서 이 조건으로 새로 받는 줄 0개라 결과가 같음
- 검증: 새 테스트(수정 전 실패, 수정 뒤 통과), pytest 113개 통과·7개 건너뜀(DB 없이), ruff 통과

## 2026-10-31 — 마이그레이션 이력 표 미결에 `apply.py` 재적용 한계 기재

- 기준: PR #71 데이터 엔지니어링·인프라(주영) 리뷰(10월 31일) 참고 항목
- 바꾼 것: `docs/architecture.md` 8절 「RDS 적용 뒤 마이그레이션 이력 표」 줄에, 이미 만든 DB에 `db/apply.py`를 다시 돌려도 CHECK가 바뀌지 않아 `viewer_tree` 적재가 CHECK 위반으로 실패하는 예를 적음
- 바꾸지 않은 것: `db/apply.py`. 로컬은 DB를 새로 만들어 적용하면 되고 실패가 적재 때 바로 드러나므로, 이력 표는 RDS 적용 전에 정함

## 2026-10-31 — `raw_object.file_role`에 `viewer_tree` 추가, 뷰어 목차 적재 (#68)

- 기준: PR #63 데이터 엔지니어링·인프라(주영) 리뷰(10월 24일) 4번, [원본 보관 규칙](docs/storage-and-failure-rules.md) 「`raw_object` 행이 없는 객체는 고아」
- 수집 유지 확인: DART 수집기가 뷰어 목차로 본문 PDF·표지 HTML 위치를 찾고 문서마다 다시 받음(`collectors/dart.py` `REQUIRED_ROLES`). 그만 쓸 파일이 아니므로 행을 둠
- 바꾼 것
  - `docs/schema.dbml` `file_role_enum`에 `viewer_tree`(본문 비대상) 추가. `docs/schema-catalog.md`, `docs/storage-and-failure-rules.md`의 역할 목록과 본문 비대상 목록에 반영
  - `db/migrations/001_erd_v2_2.sql` `raw_object_file_role_check`에 추가. RDS 적용 전이라 001을 고침. 이미 001을 적용한 로컬 DB는 `IF NOT EXISTS`라 CHECK가 바뀌지 않으므로 DB를 새로 만들어 적용
  - `local_load.py` `ROLE_FORMAT`에 `viewer_tree`(html) 추가
- 바꾸지 않은 것: 수집기, enum 수(27, 값만 추가)
- 검증: 새 DB(`signal_v68`)에 적용 뒤 prep-7 적재 `raw_object` 1,858(본문 PDF 502, 표지 HTML 503, 표지 XML 349, 뷰어 목차 504 = `raw/dart/*/viewer_tree__v*.html` 504개). 두 번 적재해 5개 표 행 수·md5 같음. 적재 점검 전 항목 통과. `@dbml/core` 표 17·관계 42·enum 27. pytest 102개, ruff, `git diff --check` 통과

## 2026-10-31 — 적재 점검 3개 보강, 다시 적재 때 다른 출처 행 보호 (#69)

- 기준: PR #63 리뷰(10월 29일 데이터 엔지니어링·인프라(주영)의 실데이터 점검 코멘트), [데이터 테이블·ERD 설계](docs/data-model.md) 「적재 검증 규칙」 7
- 바꾼 것
  - `load_checks.py`: R7 항목 2개 추가. `EXTRACT_OK` 절인데 범위·본문이 NULL인 절(한쪽만 NULL은 DDL `section_char_range_check`가 막고, 셋 다 NULL은 DDL을 통과함), (파일, 파서 버전) 안에서 앞 절 끝보다 먼저 시작하는 절(형제 구간 겹침)
  - `section_text`와 `text.txt` 구간 대조를 표본 200개에서 전수로 바꿈. 경로 순으로 읽어 `text.txt`는 파일마다 한 번만 읽음
  - `local_load.py`: 비울 표에 DART 밖 출처 `document`·`raw_object`나 EXTRACT가 아닌 `pipeline_run`이 있으면 `--force` 없이는 멈춤. 지금까지는 하위 표(`score` 등)만 확인했음
  - `local_load.py`: 검사 전에 비울 표와 하위 표를 TRUNCATE와 같은 잠금(ACCESS EXCLUSIVE)으로 잠금. 검사와 TRUNCATE 사이에 다른 트랜잭션이 보호 행을 넣지 못함(CodeRabbit 리뷰)
  - `tests/test_load_db.py` 신설: `TEST_DATABASE_URL`이 가리키는 빈 DB에 DDL을 적용하고 `load()`로 넣은 뒤 위반 데이터를 넣어 FAIL·멈춤을 확인. 변수가 없으면 건너뜀(CI는 건너뜀)
- 바꾸지 않은 것: DDL. CI에 PostgreSQL 띄우기
- 검증: 로컬 prep-7 적재(10월 25일 적재본)에서 점검 전 항목 통과, 절 본문 전수 16,771개 불일치 0, 형제 구간 겹침 0. `structure.json` 501개를 직접 세어도 겹침 0. pytest 109개 통과(DB 테스트 7개 포함, 로컬 PostgreSQL 16 빈 DB), DB 없이 102개 통과·7개 건너뜀, ruff 통과. 잠금은 커밋된 DB(`signal_v68`)에서 검사 직후 다른 연결의 조회가 잠금 대기 시간 초과로 막히는 것을 확인(수정 전에는 통과)

## 2026-10-25 — 로컬 DDL을 스키마 3개로 배치, `document.distributor_id` 외래 키 제외, 시도 결과에 `STARTED` 추가 (#58)

- 기준: PR #59 데이터 엔지니어링·인프라(주영) 리뷰(10월 22일), signal-infra `docs/storage-design.md` 3.6(10월 18일 승인), [원본 보관 규칙](docs/storage-and-failure-rules.md) 「적재 순서」 1·5
- 바꾼 것
  - `db/migrations/001_erd_v2_2.sql`: 스키마 `raw`·`staging`·`mart`를 만들고 표 17개·외래 키 참조·인덱스에 스키마를 붙임(5 / 9 / 3). 검색 경로(search_path)에 의존하지 않음
  - `document.distributor_id → distributor` 외래 키 제외(raw에서 staging을 가리킴). 대신 `db/checks/document_distributor.sql`(0행이어야 함). DBML 관계는 논리 관계라 그대로 두고 메모만 추가
  - `collection_attempt.outcome` CHECK와 DBML `attempt_outcome_enum`에 `STARTED` 추가. NOT NULL은 유지
  - [데이터 테이블·ERD 설계](docs/data-model.md) 「물리 결정」 6 추가, 「DBML과 물리 형태의 차이」·「운영 규칙」 갱신. `db/apply.py` 설명에 「적용한 파일을 고치면 DB를 새로 만듦」 추가
- 바꾸지 않은 것: 계정·권한(grant)·기본 권한은 RDS 구축 때 별도 마이그레이션. DBML 표에 스키마 이름을 붙이지 않음
- 검증: 빈 DB에 3회 적용 오류 0건, 2·3회째 스키마 덤프 같음. 스키마별 표 5 / 9 / 3, `public` 0, 외래 키 41, CHECK 63, 일반 인덱스 14, NOT NULL 칼럼 127. `@dbml/core` 파싱 표 17·관계 42·enum 27. pytest 98개 통과(스키마별 표 수 대조 추가), ruff 통과

## 2026-10-22 — 파이프라인 아키텍처 초안 작성

- 기준: 11차 미팅(10월 14일) Week 6 할 일 「아키텍처 초안 공유」, 저장 계층 설계(signal-infra PR #28, 10월 19일 병합), 원본 보관 규칙·ERD v2.2(`dev`), PR #47·#51·#63 코드
- [파이프라인 아키텍처 초안](docs/architecture.md) 신설
  - 1절 한 장 그림: 저장 계층 설계 5절 그림에 EC2 안 작업 4개·로컬 디스크·표 이름을 겹침. 그림은 draw.io로 그린 `docs/images/architecture.drawio.svg`
  - 2절 실행 단위: DAG 2개(`signal_extract`·`signal_score`), DAG run 1회 = `run_id` 1개, `uv run` BashOperator, 실행 기록은 끝에 1회 업로드(실패 실행도 업로드하는 예외는 제안)
  - 3절 단계별 입출력 표(EXTRACT 5작업·SCORE 5작업), 로컬 → S3 경로 대응
  - 4절 실행 환경: Airflow·signal-pipeline 가상환경 분리(10월 18일 충돌 확인), 작업이 받는 설정, 로컬 디스크
  - 5절 인프라 결정 6건 의견(권고안 그대로, 법인 키 신청 시점만 다름), Airflow 2.11.2 유지와 3.x 미시험 이유
  - 6절 코드와 설계 차이 8건, 7절 Week 7 확인 항목, 8절 미결 7건
- [README](docs/README.md): 읽는 순서 9번과 2단계 상태 갱신
- 바꾸지 않은 것: 저장 계층 설계(signal-infra), `pipeline-flow.md`(9월 30일 초안 유지. 11월 4일 Flow 설계에서 통합), 코드
- 수행하지 않은 것: Airflow 3.x 메모리 실측, Airflow 2.11.2 Python 지원 범위 확인(Week 7)

## 2026-10-21 — 로컬 PostgreSQL에 수집·절 분할 결과 4개 표 적재 (#62)

- 기준: 11차 미팅(10월 14일) 안건 7. 11월 12일 원점수 산출의 기준 실행 환경을 로컬 PostgreSQL로 둠. 적재 입력의 파서 버전은 추출기와 같은 값(`extract.parser_version()`, 이 브랜치에서는 prep-7)
- 바꾼 것: [local_load.py](src/signal_pipeline/loading/local_load.py) 신설. `document`·`raw_object`·`file_extraction`·`section`과 외래 키로 꼭 필요한 `pipeline_run` 1행을 적재
  - 다시 적재: 트랜잭션 하나에서 `TRUNCATE ... RESTART IDENTITY CASCADE` 뒤 자연키 순으로 넣음. 시각은 입력 파일 값만 써서 두 번 실행해도 ID·내용이 같음. CASCADE로 같이 비워질 하위 표(`score` 등)에 행이 있으면 `--force` 없이는 멈춤. 하위 표는 표 이름 문자열이 아니라 oid로 따라감(검색 경로가 달라도 빠지지 않음)
  - 스키마: 접속 옵션으로 검색 경로를 `raw,staging,mart`로 둠. `TRUNCATE` 대상은 스키마를 붙여 씀
  - 이 스크립트는 로컬 기준선용 일회성 적재. DAG 적재는 `file_extraction` 재사용·덮어쓰기 규칙 때문에 upsert로 Week 7에 따로 만듦
  - 추출 기록: prep-7 전체 실행 중 마지막 것(`runs/extract-20261013T112709Z-dad0`). `text.txt`·`structure.json` 해시를 추출 기록과, `structure.json`의 원본 해시·파서 버전을 `raw_object`와 대조해 다르면 멈춤
  - `document`: `received_date`는 접수번호 앞 8자리. `report_name`·`is_correction`·`document_type`은 목록 응답(`raw/dart/_list/`)의 `report_nm`에서 수집기와 같은 규칙(`classify_report`)으로 정함. 목록 레코드 원문은 `source_record_payload`. 목록에 없거나 투자설명서가 아닌 접수면 멈춤. 본문 PDF 파일명의 「간이」는 문서 종류에 쓰지 않음(PR #63 리뷰: 해당 2건은 정정 투자설명서 접수에 첨부 본문만 간이투자설명서 파일). 표지 HTML 파싱이 필요한 칼럼은 Week 7
  - `raw_object.source_object_key`는 `{접수번호}/{file_role}`. 뷰어 목차(`viewer_tree`)는 `file_role` enum에 없어 적재하지 않음(enum 추가는 후속 이슈)
  - PDF 바이트가 같은 두 문서(20260918000190, 20260918000389)는 문서마다 `raw_object`·`section`을 따로 둠([원본 보관 규칙](docs/storage-and-failure-rules.md): 같은 바이트가 여러 문서에 나오면 각 문서의 연결을 남김)
- 결과(10월 25일, 로컬 `signal-pg-local`, 스키마 3개 DDL): `document` 504(정정 469, 정정 아님 35, 모두 투자설명서), `raw_object` 1,354(본문 PDF 502, 표지 HTML 503, 표지 XML 349), `file_extraction` 502, `section` 17,251(`structure.json` 501개 합계 17,217 + 중복 문서 34). 경계 실패 480개는 글자 위치·본문 NULL. 실행 약 9초. `db/checks/document_distributor.sql` 0행
- 검증
  - 두 번 실행: 5개 표의 행 수와 전체 내용 md5가 같음
  - CASCADE 보호: 롤백할 트랜잭션에서 `raw.source_watermark`에 1행을 넣으면 검색 경로가 `raw,staging,mart`일 때와 `public`일 때 모두 `raw.source_watermark`를 찾아 멈춤
  - 원본 대조(전수): 문서별 절 수 차이 0건, 찾은 절 16,771개의 `section_text`가 `text.txt` 잘라 낸 값과 모두 같음, 표본 10개 절의 위치·제목 일치, 외래 키 고아·자연키 중복 0건, `raw_object.sha256`과 `.meta.json` 불일치 0건
  - pytest 101개 통과(목록 기반 문서 종류, 목록에 없는 접수 테스트 추가), `ruff format`·`ruff check` 통과
- 적재 결과 점검 [load_checks.py](src/signal_pipeline/loading/load_checks.py)(읽기 전용, 10월 25일): 11차 미팅 로컬 점검 체크리스트(행 수·외래 키 고아·경계 실패 범위 NULL·파서 버전·원본과 `derived/` 해시 전수)와 [데이터 테이블·ERD 설계](docs/data-model.md) 「적재 검증 규칙」 중 적재한 표에 해당하는 1·4·6·7·12·16·17, `document` 목록 기반 칼럼 결측. 기대 행 수는 디스크 입력에서 다시 셈. 하나라도 실패하면 종료 코드 1. 10월 25일 21개 항목 모두 통과, 가동 점검 대조표에 기록. DDL 오류 0과 2회 실행 비교는 `db/apply.py`·`local_load --checksum`으로 따로 확인

## 2026-10-21 — 절 경계 보완 규칙 2개, 파서 버전 prep-8 (#60)

- 기준: prep-7 502건의 절 경계 실패(`SECTION_BOUNDARY_NOT_FOUND`) 483개 원인 분석과 보완 규칙 시험(PM(대현), 10월 20일, 테스트&리서치 문서 「절 경계 실패 483개 절 원인 분석과 보완 규칙 시험」)
- 바꾼 것([dart_sections.py](src/signal_pipeline/parsing/dart_sections.py), [extract.py](src/signal_pipeline/parsing/extract.py))
  - 부 표제 거르기: 목차 뒤 「제N부」 줄 뒤에 글이 있으면 목차 부 제목 앞 4글자가 들어 있거나 유사도 0.6 이상일 때만 표제로 봄. 제1부 본문의 「제2부 중 … 참고하시기 바랍니다」를 표제로 잡아 제1부 뒷부분이 제2부로 들어가던 문제(실패 100개). 글자가 두 번씩 찍힌 표제(「제제 33 부부」)는 한 번씩으로 되돌림
  - 절 시작 네 번째 규칙: 기존 세 규칙이 모두 실패하면 앞 절 뒤 같은 번호의 40자 이하 줄 중 목차 제목과 유사도(`difflib.SequenceMatcher`)가 가장 높은 줄(0.6 이상)을 받음. 번호 뒤 점이 빠진 줄(「2 연도별 설정 및 판매 현황」)도 받음. 합본 관련회사 절은 받지 않음
- 결과(prep-7 `text.txt` 501건에 저장소 파서 재실행, 구조 없는 2건 제외): 목차 절 실패 480 → 41, 절 적중률 97.00%(15,535/16,015) → 99.74%(15,974/16,015). prep-7에서 찾은 절의 시작 위치 변화 0, 사라짐 0, 절 범위 규칙 위반 0. 앞 절에 합쳐져 있던 절이 분리되어 끝 위치가 바뀐 절 348개, 부 범위가 바뀐 문서 26건
- 남은 41개: 목차는 회사별·본문은 합본인 관련회사 절 17, 본문에 절 없음 12, 제목이 완전히 다름 5, 유사도 0.6 미만 3, 절 순서 뒤바뀜 2, 글자 번호(「다.」) 하위 항목 1, 목차에 같은 제목 두 번 1. 억지로 맞추면 오검출이라 실패로 둠
- 바꾸지 않은 것: `structure.json` 형식, 관련회사 절 처리, 유사도 0.6보다 낮은 기준·동의어 목록(시험에서 효과 없음 또는 오검출 위험)
- 유사도 규칙은 뒤 절이 앞의 세 규칙으로 잡히는 줄보다 앞에서만 찾음. 목차 부 제목이 4글자 미만이면 제목 전체로 대조, 목차 부 표제의 겹친 글자도 되돌림(PR #61 코드래빗 리뷰). 반영 뒤 502건 수치 같음
- 목차 「제N부」 단독 줄 다음이 절 항목(「1. 투자대상」)이면 부 제목을 비워 둠. 그 절 제목을 부 제목으로 쓰면 본문 「제1부 모집 …」 표제가 걸러져 분할에 실패함(PR #61 데이터 엔지니어링·인프라(주영) 재현, 10월 24일). 반영 뒤 502건 수치 같음
- 검증: pytest 107개 통과(다른 부 언급 문장, 부 제목 한두 글자 차이, 제목 가운데가 다른 절·점 빠진 번호, 같은 번호의 다른 제목은 받지 않음, 겹친 글자 표제, 뒤 절 안 번호 목록 줄, 짧은 부 제목, 목차 부 표제 다음 절 항목 테스트 추가), `ruff format`·`ruff check` 통과

## 2026-10-14 — 결정 대기 E 확정(구분 칼럼 + 값 칼럼), `.meta.json` 확정, 해시 규칙·기록 순서 보강

- 기준: 11차 미팅(10월 14일) 안건 4. 데이터 엔지니어링·인프라(주영) 10월 13일 PR #43 답변과 PM(대현) 10월 14일 크로스체크
- E: `product.kofia_fund_code`·`standard_code` 두 칼럼을 `std_code_scheme`(enum K55/KR5/KRM/OTHER) + `std_code`(varchar 12)로 교체. enum 26 → 27개. 조인은 (체계, 값) 쌍으로만([매칭 규칙](docs/matching-rules.md) 「코드 체계 분기」)
- 크로스체크(금투협 수시공시 표본 1,499행, 고유 코드 1,200건): 상품 1건이 두 체계 코드를 가지는 경우 0건. ETF 대조 표본 938종목도 0건. 같은 `fund_key` 안에서 클래스마다 체계가 다른 묶음 29개(클래스 2개 이상 88개 중) → 「같은 펀드는 같은 체계」 가정 금지 규칙 추가
- 미결 2건 삭제: K55·KR5·KRM 밖 접두 보존 위치(OTHER로 흡수, [데이터 테이블·ERD 설계](docs/data-model.md)·[매칭 규칙](docs/matching-rules.md)), 스냅숏형 소스 `.meta.json`(둔다, [원본 보관 규칙](docs/storage-and-failure-rules.md))
- `input_sha256` 해시 규칙에 「유니코드 정규화 안 함」, 「절 잇는 순서는 `request.json`의 `inputs` 순서」 추가. 적재 순서 1·5를 「시작 행 기록 → 결과 갱신」으로 명시
- 기록 문서(records)는 본문을 두지 않고 J7·금투협 검증 결정 줄에 바뀐 저장 방식 주석만 추가
- 검증: `@dbml/cli` dbml2sql 파싱, `git diff --check`

## 2026-10-13 — 제4부 관련회사 절: 목차 합본·본문 분리 문서 대응, 파서 버전 prep-7 (#50)

- 기준: PR #51 데이터 사이언스(다빈) 표본 검토(10월 12일) 지적 2번(표본 31번, 목차는 「기타 집합투자기구 관련회사」 한 절인데 본문은 회사별 절)
- 실측(prep-6 502건): 목차 합본·본문 분리 31건. 31건 모두 관련회사 본문이 앞 절로 들어감(문서당 2,458~4,530자, 합계 85,102자). 제4부 밖으로는 번지지 않음
- 바꾼 것([dart_sections.py](src/signal_pipeline/parsing/dart_sections.py), [extract.py](src/signal_pipeline/parsing/extract.py))
  - 목차 제4부 마지막 절이 「기타 … 관련회사」이면, 마지막으로 찾은 절 뒤에서 관련회사 이름(집합투자재산 관리·보관회사, 일반사무관리회사, 집합투자기구 평가회사, 채권평가회사, ESG 평가 등)으로 시작하는 「N.」 줄을 절로 받음. 제목 40자 이하, 번호가 커질 때만. 아무 「N.」 줄이나 받으면 번호 목록 232줄(33건)을 잘못 잡아 쓰지 않음
  - `structure.json`: 절에 `in_toc`(목차 절 true, 본문에서만 찾은 절 false, 요약정보·other null), 최상위에 `toc_replaced_sections`(본문 절로 대신한 목차 절. 경계 실패로 세지 않음)
  - 요약 `body_found`는 찾았거나 대신한 목차 절 수(`toc_section_count`를 넘지 않음), 목차에 없는 본문 절 수는 `body_only`
- 결과(`--workers 4`, 502/502 EXTRACT_OK): 31건 모두 관련회사 절을 찾음(본문 절 126개, 대신한 목차 절 30개). 절 적중 15,567 → 15,597/16,080(96.8% → 97.0%). 나머지 470건은 prep-6과 절·블록·텍스트가 같음
- 독립 검증(관련회사 이름 목록을 쓰지 않음): 31건 중 10건을 PDF 글자 크기·굵기·위치로 읽은 절 표제와 대조해 불일치 0건. 목차·본문 모두 합본인 문서 10건은 PDF에서도 합본(관련회사가 「가.」「나.」 하위 항목). 31건 제4부 경계는 이어지고 겹침 없음
- 남은 것: 목차·본문 모두 분리인데 목차에 없는 「7. ESG 평가회사」 절이 있는 3건, 목차는 분리·본문은 합본인 4건, 목차에 제4부 절이 없는 15건, 목차·본문 제목이 다른 절(예: 「수탁회사」 / 「신탁업자」)은 그대로. `docs/processing-requirements.md` 4-6에 새 필드 2개 반영은 데이터 엔지니어링·인프라(주영) 후속 PR에 요청
- 검증: pytest 96개 통과(목차 합본·본문 분리 받음, 목차·본문 합본의 번호 목록은 받지 않음 테스트 추가), `ruff format`·`ruff check` 통과

## 2026-10-13 — 금감원 제재 `inputDate` 판정 확정, 제재공시 법인 매칭 실패 사유 2개 추가

- 기준: 제재공시 목록 수집·매핑 검토 실측(PM(대현), 10월 13일). OPEN API 13회 호출, 제재공시 게시판 표본 63건, 법인 매칭 표본 20건
- `inputDate` 판정: 10월 1일~13일 조회 12건 중 10건이 사건일 9월·입력일 10월이라 확정. [원본 보관 규칙](docs/storage-and-failure-rules.md)·[소스 확인](docs/data-sources.md) 미결 행을 지우고 본문에 근거를 적음. API로 받을 수 있는 자료가 2026-09-03 입력분 이후뿐이라는 실측도 [소스 확인](docs/data-sources.md)에 적음
- 실패 사유 2개 추가([schema.dbml](docs/schema.dbml) `failure_reason_enum`, [매칭 규칙](docs/matching-rules.md), [스키마 명세](docs/schema-catalog.md)): `OUT_OF_SCOPE_SECTOR`(펀드를 판매·운용하지 않는 업권), `NOT_IN_MASTER`(대상 업권이지만 금투협 대응표에 없음을 검수로 확인). 둘 다 실패율 분모에서 제외. 표·칼럼 추가 없음
- 표본 20건 결과: 법인 매핑 14건(판매사 6, 운용사 7, 둘 다 1), 대상 외 2건, 대응표에 없음 3건, 표기 차이 1건(대응표 이름 「하나은행(구.KEB하나은행)」). 상품을 특정할 수 있는 첨부 0/8
- 바꾸지 않은 것: 표·관계·enum 종류 수(enum 값만 2개 추가), 칼럼. 괄호 안 옛 상호를 별칭으로 쓰는 정규화 단계 추가는 제안만 함(데이터 엔지니어링·인프라(주영) 확인 뒤)
- 검증: `@dbml/cli` dbml2sql 파싱 통과. `git diff --check` 통과

## 2026-10-13 — 위험등급 2(클래스 등급 불일치 기록 위치) 기본값으로 확정

- 기준: PM(대현) 10월 13일 결정. 별도 표 전환 기준이던 클래스 간 등급 차이 건수는 받지 않았고, PR #49 데이터 처리 요구 명세가 이 기본값을 전제로 병합됨
- 바꾼 것: [데이터 테이블·ERD 설계](docs/data-model.md) 상단 상태 표·「v2.2」 결정 상태 표·「상품과 법인」·「미결」, [매칭 규칙](docs/matching-rules.md), [스키마 명세](docs/schema-catalog.md), [schema.dbml](docs/schema.dbml) `CLASS_GRADE_MISMATCH` Note의 「결정 대기」를 확정으로 바꿈. 기록 위치는 match_failure 실패 사유 `CLASS_GRADE_MISMATCH` + 상세 JSON, 별도 표 없음
- 바꾸지 않은 것: 표·관계·enum 수, 칼럼. `processing-requirements.md` 「v2.2 결정 대기 기본값」 문구(데이터 엔지니어링·인프라(주영) 담당 문서)
- 검증: `@dbml/cli` dbml2sql 파싱 통과. `git diff --check` 통과

## 2026-10-12 — PR #51 리뷰 반영: `structure.json` 4-6 형식, 표 분리 실패 분리, 실행 기록 즉시 기록 (#50)

- 기준: PR #51 리뷰 댓글(10월 11일, 검토 요청 5건 답변과 PR #49 4-6 반영 요청), PR #49 `docs/processing-requirements.md` 4-6
- 파서 버전 `pdfplumber-0.11_prep-5`. `structure.json` 형식이 바뀌어 새 경로로 다시 추출함
- 필드 이름을 PR #43 설계에 맞춤(10월 12일 PM 결정, `file_extraction` 칼럼 이름과 같게): `schema_version` → `contract_version`(값 3), `text_sha256` → `canonical_text_sha256`, `text_path` → `canonical_text_path`. 실행 기록은 `structure_path`·`structure_sha256` → `structure_manifest_path`·`structure_manifest_sha256`. 원본은 `raw_sha256` 유지
- `structure.json`
  - 최상위 `table_regions`·`page_furniture_regions` → `blocks` 원소(`kind`, `char_start`, `char_end`, 시작 위치 순)
  - 새 블록 3종: `subheading`(「가.」 level 1, 「(1)」 level 2. 범위를 찾은 본문 절 안에서만, 표·머리글 안 줄은 제외), `summary_label`(요약정보 구간 안 표의 첫 열 칸), `emphasis`(굵게 보이는지, `font`/`stroke`, 색 `#RRGGBB`, 검정이면 null)
  - 외곽선 덧그리기는 PDF 글자 그리기 방식(Tr 1·2·5·6)으로 판별. pdfminer가 글자에 이 값을 남기지 않아 `pdf_layout._track_render_mode`에서 글자를 만들 때 붙임
  - 색은 4-6대로 검정만 null. MS Word 문서는 본문이 짙은 회색(#3B3838)이라 본문 줄도 `emphasis` 블록으로 남음
  - `table_split_status`(OK/FAILED) 추가. `find_tables` 오류는 파일 실패가 아니라 표 분리 실패로 기록: 표·첫 열 칸 없음, 텍스트·절은 그대로, 구조가 있으면 `structure_status = PARTIAL`, 실행 기록 `error_reason`에 「표 분리 실패: 쪽·오류」. 표 분리가 실패한 결과는 다음 실행에서 건너뛰지 않고 다시 추출
  - `headings_source` 삭제. 책갈피가 없으면 `bookmark_check = null`. 대조할 때 숫자가 아닌 절 번호는 건너뜀
- 실행
  - `extraction_attempts.jsonl`을 파일 하나가 끝날 때마다 덧붙임(끝난 순서). 부모 프로세스가 도중에 멈춰도 끝난 파일 기록은 남음
  - 부모 프로세스는 파일별 `structure` 전체 대신 요약에 필요한 값만 받음(`extract.digest`)
  - 동시 작업 수 기본값 4 → 환경 변수 `EXTRACT_WORKERS`, 없으면 2(PR #28 Airflow 동시 작업 2). `--workers`로 덮어씀
  - 실행 요약에 블록 종류별 개수, 표 분리 실패 문서 수 추가. 표 안 글자 비율은 표 분리가 성공한 문서만
- 결과(10월 12일, 표본 40건, `--workers 2`): 텍스트화 40/40, 「제N부」 미검출 1건(20260903000270, 간이투자설명서만 담긴 PDF), 절 적중 1,195/1,230, 표 분리 실패 0건. 블록 수 emphasis 31,612·subheading 4,814·table 4,274·page_furniture 3,506·summary_label 2,064. `structure.json` 최대 0.55MB. 처리 시간 140초, 최대 메모리 약 107MB(arm64)
- 검증: pytest 95개 통과(제목 앞부분 일치, 번호 목록 줄 제외, 앞 문장에 붙은 부 표제, 블록 형식·정렬, 하위 제목 범위·표 안 줄 제외, 요약정보 칸, 강조 판별·색 변환(검정만 null), 표 분리 실패 → PARTIAL·재추출, 실행 기록 즉시 기록 순서, 동시 작업 수 환경 변수), `ruff format`·`ruff check` 통과
- 절 분할 보완(파서 버전 `prep-6`, PR #51 데이터 사이언스(다빈) 표본 검토 10월 12일)
  - 목차 제목과 본문 제목 중 짧은 쪽이 긴 쪽의 앞부분이면 같은 절로 봄(목차 「운용전문인력에 관한 사항」 / 본문 「5. 운용전문인력」). 절 번호가 같고, 겹치는 앞부분 4자 이상, 본문 줄 40자 이하일 때만(본문 번호 목록 줄 제외)
  - 앞 문장 끝에 붙은 부 표제(「…업무 등제 5부. 기타 …」)를 찾음. pdfplumber가 세로 간격이 좁은 두 줄을 한 줄로 합쳐 생김. 목차에 있는데 본문에서 못 찾은 부만, 앞뒤로 찾은 부 사이에서만, 표제 뒤 글이 목차의 부 제목과 맞을 때만(교차참조 「제5부의 내용 중 …」 제외)
  - 결과(10월 12일, 502건, `--workers 4`, 703초): 절 적중 15,567/16,080(96.8%, `prep-4` 대비 100개 늘고 잃은 절 0개), 부 적중 2,417/2,418, 5개 부를 모두 찾은 문서 498/500(20260918000258 해결)
  - 남은 것: 5부 중 4부만 찾은 2건(20260910000245, 20260916000160)은 본문에 표제 줄이 없음. 제목이 앞부분만 같은 경우가 아닌 미검출(중간 단어가 다름, 본문 오탈자, 제목이 아예 다름)은 그대로. 제4부 합본·분리(목차 1절, 본문 여러 절)는 본문 번호 목록을 절로 잘못 잡을 위험이 있어 보류
- 바꾸지 않은 것
  - `has_sentences` 판정(「다.」): 표본 40건 실측 뒤 데이터 사이언스(다빈)가 결정
  - 표 글자 범위 계산(bbox 안 첫 글자~끝 글자): 2단 배치 쪽에서 본문이 섞이는지 확인은 남음
  - `summary_label`은 명세대로 요약정보 안 모든 표의 첫 열 칸이라 위험등급 표의 「1」·「매우 높은 위험」 같은 칸도 들어감. 거를지는 데이터 사이언스(다빈) 확인 뒤
  - PR #43 문서 수정(실행별 추출 시도 기록 칼럼 목록, `structure_status` Note의 UNAVAILABLE manifest, PARTIAL 재추출 예외, `coordinate_system` 삭제)은 PR #43에서 함

## 2026-10-12 — PR #51 리뷰 반영: 실행별 추출 시도 기록 칼럼, 구조 manifest 형식, 표 분리 실패 재추출

- 기준: PR #51 리뷰 댓글(10월 11일)의 PR #43 수정 요청 4건과 PR #49 `docs/processing-requirements.md` 4-6
- 바꾼 것:
  - [원본 보관 규칙](docs/storage-and-failure-rules.md) 「추출 실패와 절 품질」: `extraction_attempts.jsonl` 칼럼 목록을 PR #51 구현과 같게 20개로 늘리고 칼럼별 뜻 추가. DB에 그대로 넣는 대상이 아니라 `file_extraction` 행의 원천이라고 명시. 「EXTRACT_OK면 재추출하지 않음」에 표 분리 실패(`table_split_status = FAILED`, 구조가 있으면 `structure_status = PARTIAL`) 예외 추가. 같은 문서 「버전·중복·재추출」 3번에도 같은 예외
  - [데이터 테이블·ERD 설계](docs/data-model.md): `structure_status` 규칙에서 UNAVAILABLE도 EXTRACT_OK이면 manifest 경로·해시 필수(부·절은 없어도 표·쪽 머리글 구간은 있음). PARTIAL에 표 분리만 실패한 경우 포함. manifest 저장 항목을 4-6 기준으로 고침(좌표·block_id 삭제). 구조 manifest 형식에서 `coordinate_system` 삭제, `raw_object_id` → `raw_sha256`, `structure_status`·`table_split_status` 추가. 처리 규칙 6에 재추출 예외
  - [3단계 입출력 Schema 설계 입력](docs/io-schema.md) 구조 manifest 행: 같은 형식으로
  - [schema.dbml](docs/schema.dbml)·[스키마 명세](docs/schema-catalog.md) `file_extraction`: `structure_status` Note, `parser_version` Note, 표 Note에 위 두 규칙. `structure_status_enum.PARTIAL` Note에 표 분리 실패 포함
- 바꾸지 않은 것: 표·관계·enum 수, 칼럼. `parser_version` 예시값(`pdftotext-24.02_prep-3`). `extract_status`의 EXTRACT_PARTIAL 뜻(일부만 복구된 문서)
- 검증: `@dbml/cli` dbml2sql 파싱 통과. `git diff --check` 통과

## 2026-10-12 — 데이터 처리 요구 명세: 8절 PR #43 답글 반영, `summary_labels` 칼럼 추가

- 기준: PR #43 PM(대현) 답글(10월 11일)
- [데이터 처리 요구 명세](docs/processing-requirements.md) 8절
  - 금감원 제재: API 정기 수집도 보류에 포함. 축 4 검증용 사례 표본 확보는 보류와 별개
  - 룩백 구간 신규 발견 수를 세는 범위 정의. 지연 일수 분포를 함께 기록
  - 다루지 않는 소스: PR #43 미결 문구와 맞춤. 금투협 판매관계는 `source` 값 이름도 함께 정함. finlife는 현재 수집 대상 아님
- 「상태」 표 기준 판: 8절을 PR #43 10월 11일 갱신분과 대조
- 2절·4-6·5절: `summary_labels` 칼럼 추가(`SIMPLE` 행, 10월 12일 다빈 요청). 표 분리 실패면 NULL, 사유 `SUMMARY_TABLE_LABELS_FAILED`
- 「상태」 표·10절: 다빈 승인(10월 12일) 기록
- 바꾸지 않은 것: 금감원 `inputDate` 재검증 미결(PR #43 문서. PM(대현)이 고치기로 함)
- 바꾸지 않은 것: 축 1·2 계산 범위, 후보 탈락·펀드 제외 구조, 본문 없는 PDF 판정(PR #49 답글로 제안, 동의 뒤 반영)

## 2026-10-11 — 소스별 구간 검증 미결 범위 정정, 금감원 제재 정기 수집 보류 반영

- 기준: 데이터 엔지니어링·인프라(주영) PR #43 리뷰(10월 11일, 룩백 재조회·소스별 구간 검증 반영분)와 10월 7일 10차 미팅 안건 3(제재공시 게시판 크롤러 보류).
- 바꾼 것:
  - [원본 보관 규칙](docs/storage-and-failure-rules.md) 「재시도와 워터마크」: PR #49 8절이 다루는 것은 5종(DART·공공데이터포털·KRX·금투협 공시·금감원 제재)뿐이라고 범위를 밝힘. 미결 행 문구를 5종으로 좁히고, 금투협 판매관계·분쟁조정, 국가법령 검증 방법 미결 2행 추가(담당 주영).
  - 같은 절 금감원 제재 행: 게시판 크롤러 보류(10차 미팅)와 API 정기 수집도 같은 검토(PM(대현), 10월 14일) 결과까지 보류함을 나눠 적음. 룩백 미정.
  - finlife 행: 「미정」을 「해당 없음(현재 수집 대상 아님)」으로. 소스 존치가 [소스 확인](docs/data-sources.md) 미결이라 「CDI 범위 제외」로 확정하지 않음.
  - KRX 행에 휴장일 확인 수단(거래소 영업일 정보), 룩백 항목에 covered_from 하한 근거(10월 5일 크롤러 실측)를 PR #49 8절과 같게 넣음.
  - [데이터 테이블·ERD 설계](docs/data-model.md) 미결 행과 [schema.dbml](docs/schema.dbml) `source_watermark` Note에서 「소스별 검증은 PR #49 8절」을 5종으로 좁힘.
- 바꾸지 않은 것: 표·관계·enum 수(표 17, 관계 42, enum 26), 칼럼 수. 리뷰 범위 밖 권고 4건(`inputDate` 재검증 미결 시점, 판매관계 `source` 값 이름, 신규 발견 수를 세는 범위, 축 4 표본 확보와 보류의 구분)은 PR 답글로 제안만 함. PR #49 8절의 금감원 제재 「상태」 칸(「10월 7일 미팅에 제안(결정 전)」)은 다른 브랜치라 그대로 둠. 「정찰 뒤 크롤러 결정」이 남은 다른 문서(pipeline-flow.md, data-sources.md, data-model.md, scoring-and-population.md)는 10월 14일 검토 결과가 나온 뒤 함께 고침.
- 검증: `@dbml/core` 파서 표 17·관계 42·enum 26 통과. `git diff --check` 통과.

## 2026-10-11 — 데이터 처리 요구 명세: PR #49 리뷰 반영과 `structure.json` 필드 정의

- 기준: PR #49 리뷰(PM(대현) 10월 7일·8일, 데이터 사이언스(다빈) 10월 10일), PR #51의 PM(대현) 요청(10월 10일), 10차 미팅(10월 7일)
- [데이터 처리 요구 명세](docs/processing-requirements.md)
  - 2절: 입력 파일 불변·재실행은 새 `score_run_id` 문장 추가. `documents.parquet`·`excluded.parquet` 위치를 `runs/{score_run_id}/`로 확정, `exports/` 사본 없음
  - 칼럼: `text_excl_tables`·`headings_source` 삭제. `source_section_no`를 문자열로 변경. 파서 버전 예시를 `pdfplumber-0.11_prep-4`로 변경
  - 4-2: 분할은 규칙, 책갈피는 검증에만 씀(10월 10일 PM 결정)
  - 4-3: ASL은 받는 쪽이 `text`에서 구간을 빼서 계산. 구간 합치기 규칙 추가. 칸 안에 문장이 있는 표는 ASL에 넣고 표를 모두 뺀 ASL은 비교용(10월 10일 다빈 결정). 텍스트·표 모두 pdfplumber
  - 4-6 신설: `structure.json` 필드(최상위, `blocks` 5종, 책갈피 대조, 표 분리 실패 시 다시 추출, 넣지 않는 것과 이유)
  - 5절: 표 분리 실패 표기를 `table_regions = NULL`로. 6절: 사유 코드 9개 확정
  - 8절: PR #43 반영 위치, PR #47 미병합, 금감원 게시판 크롤러 보류(10월 7일), 다루지 않는 소스 표시
  - 상태 표·10절: PM 승인, 다빈 의견 반영 기록
  - 미결: 결정된 4행 삭제(`documents.parquet` 위치, 사유 코드, 표 안 문장, PDF 라이브러리). `has_sentences` 판정 기준 1행 추가
- 바꾸지 않은 것
  - `structure.json` 필드 이름: PR #51 리뷰에서 확정
  - `has_sentences` 판정 기준: 「다.」 유지, PR #51 표본 실측 뒤 결정
  - `scoring-and-population.md`의 ASL 정의(「표 제외」): PM 담당 문서라 PR #49 답글로 알림
  - 8절 소스별 검증 방법

## 2026-10-10 — DART 투자설명서 텍스트 추출·절 분할과 실패율 산출 (#50)

- 범위: 크롤러가 받은 본문 PDF(`raw/dart/{접수번호}/body_pdf__v{n}.pdf`, 접수번호별 최신 판)를 텍스트로 바꾸고 부·절로 나눠, 파일·문서·절 단위 실패율을 실행마다 남긴다
- 코드(`src/signal_pipeline/parsing/`)
  - `dart_sections.py`: 순수 함수. `research/scripts/dart_sections.py` 알고리즘을 옮기고 결과를 줄 번호 대신 글자 위치(반열린 구간)로 냄. 「제N부」를 못 찾으면 `SectionSplitError`
  - `extract.py`: `pdftotext -layout -enc UTF-8`, 파서 버전 `pdftotext-{주.부}_prep-{n}`. PR #43 경로 `derived/{raw_sha256}/{parser_version}/text.txt`·`structure.json`(text.txt를 먼저 씀). `structure.json`의 `text_sha256`이 text.txt와 같으면 건너뜀. `runs/{run_id}/extraction_attempts.jsonl`은 실행 끝에 한 번 씀, `run.json`에 실패율 요약
  - #47 공통 모듈의 `_write_atomic`·`_append`를 공개 이름 `write_atomic`·`append`로 바꿈(크롤러 호출부 함께 수정)
- 실데이터에서 고친 분할 규칙(옮긴 알고리즘 기준)
  - 띄어 쓴 표제(「제 3 부」), 표제만 있는 줄, 목차 줄 끝 점선·쪽 번호를 인식(20건 중 5건 「제N부」 미검출 → 0건)
  - 절을 앞 절보다 뒤에서만 찾음. 뒤 절 제목이 앞쪽 본문에 먼저 맞아 구간이 거꾸로 잡힌 12건 해결(`prep-2`)
  - 목차 뒤에서는 앞에서 고른 부보다 번호가 큰 표제만 고름. 쪽 머리글 「제 1 부」·「제 2 부 [별첨1]」 반복으로 본문 부를 놓친 문서 해결(`prep-3`)
- 결과(10월 10일, 9월 1일~29일 공시 본문 PDF 502건, `pdftotext-24.09_prep-3`)
  - 텍스트화 502/502(100%), 파일 실패 0건
  - 「제N부」 미검출 2건(20260903000270, 20260911000012): 둘 다 간이투자설명서만 담긴 PDF라 부·절 구조 없음으로 기록
  - 부 적중 2,418/2,418, 5개 부를 모두 찾은 문서 500/500
  - 절 적중 15,475/16,080(96.2%). 문서별 최저 77.4%, 하위 10% 88.6%, 중앙값 97.1%
  - 500자 미만 절 32.1%, 깨진 문자 비율 0.3 이상 절 0건(두 기준 모두 미검증 잠정값). 처리 시간 약 2분(arm64)
  - 접수번호 2건(20260918000190, 20260918000389)은 PDF 바이트가 같아 파생 텍스트 하나를 함께 씀
- 형식 메모: `extraction_attempts.jsonl` 칼럼은 PR #43 목록에 `raw_storage_path`·`source_key`·`structure_status`·`text_*`·`structure_*`·`section_count`·`section_found_count`를 더함. DB 전이라 `raw_object_id`는 null
- 검증: pytest 59개 통과(분할 규칙·글자 위치 불변식·회귀 3건, 건너뛰기·실패 기록, pdftotext 시간 제한·파일 단위 오류 격리), `ruff format`·`ruff check` 통과
- PR #51 CodeRabbit 리뷰 반영(10월 10일): 목차 뒤 본문 「제N부」 표제가 1~2개면 목차 표제를 부로 쓰지 않고 구조 없음으로 기록(502건 중 해당 0건이라 결과 변화 없음), pdftotext 300초 시간 제한, 파일 1건의 예상 밖 오류는 `EXTRACT_FAILED`로 기록하고 실행 계속
- 수행하지 않은 것(1차): 표 영역·`blocks`(PR #49), 간이투자설명서 구간 분리, `canonical_section_code` 값, DB 적재, S3 업로드, OCR, 데이터 사이언스(다빈) 표본 검토 → 표 영역은 아래 2차에서 함

### 2차 변경 (PM 결정 10월 10일, 파서 버전 `pdfplumber-0.11_prep-4`)

- 결정 2건
  - PDF 추출 라이브러리를 pdfplumber(MIT)로 통일. PR #49 4-3의 「남는 제약」(표를 찾은 도구와 텍스트를 만든 도구가 같아야 함) 때문에 텍스트 추출도 pdftotext에서 pdfplumber로 바꿈
  - `source_section_no`는 문자열 유지(PR #43 ERD 기준). 코드 변경 없음
- 텍스트 추출(`pdf_layout.py` 신설, `extract.py`)
  - 쪽마다 보이지 않는 요소(흰색으로 채우고 외곽선 없는 사각형, 흰색 선; 패턴 등 숫자가 아닌 색은 보이는 것)를 뺀 쪽에서 layout 텍스트와 표(`find_tables` 기본 설정)를 같이 얻음. 쪽 사이는 `\f`, UTF-8·LF
  - 출력 글자마다 원래 PDF 글자(pdfplumber text map)를 알 수 있어 표 bbox를 글자 범위로 바꿈(글자 중심이 bbox 안인 첫 글자~끝 글자)
  - 줄 끝 공백과 쪽 앞뒤 빈 줄은 뗌. NUL(일부 PDF가 공백 대신 냄)과 `\r`은 공백으로 바꿈
  - pdfplumber 기본 layout은 글자 묶음(똑바른 글자·회전 글자) 순서대로 줄을 쌓아, 쪽 머리글을 나중에 그린 PDF에서 「제3부 …」 표제가 쪽 끝으로 밀림(41건). 글자를 위 → 아래로 다시 정렬해 만듦(`layout_textmap`)
- `structure.json`(스키마 2, PR #49 2절·4-2·4-3)
  - 절 원소: `section_title` → `title`(본문 줄 제목 그대로, 못 찾은 절은 목차 제목), `title_char_start`·`title_char_end`(제목 줄 범위) 추가, `char_start`는 제목 줄 시작 포함. `section_kind` = `body` / `summary` / `other`, 요약정보·other는 `part_seq`·`source_section_no`가 null, `section_seq`는 글자 위치 순 전역 순번
  - 요약정보 시작: 줄 시작의 「[요약정보]」·「<요약정보>」(없으면 「요약정보」만 있는 줄). 다음 줄이 「제N부」면 목차 항목이라 건너뜀. 끝: 목차가 뒤에 없으면 첫 본문 부 직전, 요약정보 뒤에 정식 투자설명서의 표지·목차가 오는 문서(109건)는 그 목차가 있는 쪽의 시작까지. 그 사이와 맨 앞은 `other`. 「제N부」를 못 찾은 문서는 요약정보 끝을 정할 수 없어 구간을 만들지 않음
  - `page_furniture_regions`: 쪽마다 첫·끝 줄 중 숫자를 #로 바꿨을 때 쪽의 30% 이상(최소 3쪽)에서 반복되는 줄, 쪽 번호만 있는 끝 줄. 텍스트에서 지우지 않음
  - `table_regions`: `{char_start, char_end, has_sentences}`. `has_sentences`는 표 안에 「다.」로 끝나는 문장이 있음
  - `headings_source`: PDF 책갈피가 있으면 `BOOKMARK`, 없으면 `RULE`. 분할은 두 경우 모두 지금 규칙(RULE) 그대로. 책갈피가 있는 문서는 규칙으로 찾은 부·절을 책갈피와 대조한 개수를 `bookmark_check`에 남기고 요약에 재현율·정밀도를 냄
  - `structure_status`(AVAILABLE / UNAVAILABLE)를 `structure.json`에도 기록. 「제N부」를 못 찾은 문서(UNAVAILABLE)도 `structure.json`을 씀(표·머리글 구간은 있고 `parts`·`sections`는 빈 목록)
- 실행(`extract.py`, `parallel.py` 신설)
  - 건너뛰기: `structure.json`의 `text_sha256`이 `text.txt`와 같은 EXTRACT_OK 문서 전부(UNAVAILABLE 포함)
  - 파일 단위 병렬(기본 4개, `--workers`). 파일마다 별도 프로세스(spawn)를 띄우고 300초가 지나면 프로세스를 종료해 `EXTRACT_FAILED`(`timeout`)로 기록. 기록 순서는 입력 순서. 프로세스가 결과 없이 끝난 경우도 같은 방식으로 기록(`died`)
  - 결과는 파이프 대신 임시 파일(pickle, `.tmp`에 쓴 뒤 교체)로 받고, 부모는 `multiprocessing.connection.wait`로 프로세스 종료 신호를 기다림. 파이프 수신 대기로 300초 제한이 무시되던 문제(PR #51 CodeRabbit 지적)와, 결과가 크면 자식이 파이프에 막히던 문제를 함께 해결(10월 10일)
- 분할 규칙 보완(layout 텍스트에서 나타난 형태, 각각 시험 추가)
  - 표제 줄 길이는 연속 공백을 하나로 보고 잼(글자 간격 공백으로 60자를 넘어 놓친 문서)
  - 목차 옆 세로 글자(「CONTENTS」)가 줄 앞에 붙은 형태를 인식(7건)
- 결과(10월 10일, 같은 502건, `pdfplumber-0.11_prep-4`; 괄호는 `pdftotext-24.09_prep-3`)
  - 텍스트화 502/502(502/502), 파일 실패 0건. 「제N부」 미검출 2건(2건, 같은 문서 둘)
  - 부 적중 2,416/2,418(2,418/2,418), 5개 부를 모두 찾은 문서 497/500(500/500). 절 적중 15,467/16,080(15,475/16,080, 96.2%). 문서별 최저 64.5%(77.4%), 하위 10% 88.6%(88.6%), 중앙값 97.1%(97.1%)
  - 요약정보 구간이 있는 문서 469건(줄 시작 표시가 있는 문서 중 목차 항목뿐인 24건은 요약정보 없음으로 봄). 머리글 구간이 있는 문서 499건
  - 표 51,328개, 표가 하나도 없는 문서 0건, 문장이 든 표 15,754개. 표 안 글자 비율 중앙값 55.0%(PR #49 10월 7일 확인은 생성 도구별 40~53%; 이번 값은 표 구간에 칸 사이 공백이 포함돼 5~10%p 높음)
  - 책갈피 문서 149건: 부 재현율 100%·정밀도 96.0%, 절 재현율 95.9%·정밀도 90.3%
  - 처리 시간 655초(4개 병렬, arm64). 같은 명령 두 번째 실행은 502건 모두 `SKIPPED_EXISTING_OK`(20초)
  - 5개 부 중 4개만 찾은 문서 3건(prep-3은 5개): 본문 부 표제가 한 줄로 잡히지 않음. 확인한 1건은 표제가 앞 문장 끝에 붙음(pdfplumber가 세로 간격이 가까운 줄을 한 줄로 합침). 규칙을 맞추지 않고 그대로 둠
  - 깨진 PDF 확인(임시 폴더): 0바이트·시그니처 없음은 `EXTRACT_UNSUPPORTED_FORMAT`, 잘린 PDF·본문 없는 PDF는 `EXTRACT_FAILED`(pdfplumber 오류 사유), 시간 제한 3초로 줄이면 117쪽 PDF가 `timeout`으로 끝남
- 검증: pytest 83개 통과(기존 59개 유지·수정 + 요약정보·other, 제목 줄 범위, 머리글, 표 bbox → 글자 범위, 색 판정, 쪽 안 줄 정렬, UNAVAILABLE 건너뛰기, 시간 초과·프로세스 종료·큰 결과(500만 자)와 결과 없는 종료, 책갈피 대조), `ruff format`·`ruff check` 통과
- 바꾸지 않은 것: 분할 알고리즘(RULE), 책갈피 우선 분할(대조 결과를 PM이 본 뒤 정함), `source_section_no` 문자열, `canonical_section_code`(null), `blocks`(null), 하위 제목(「가.」「(1)」) 구간
- 수행하지 않은 것(2차): 문장이 든 표를 ASL에서 뺄지 정하는 일(데이터 사이언스(다빈)), DB 적재, S3 업로드, OCR, 간이투자설명서만 담긴 PDF 2건의 구조화

## 2026-10-09 — 실행별 추출 시도 기록 위치 확정, 워터마크 갱신 순서 정정, LLM 입력 해시 추가

- 기준: 데이터 엔지니어링·인프라(주영) PR #43 리뷰 1번(10월 6일)과 PM(대현) 10월 9일 결정. 10월 14일 가동 점검의 「파싱 실패율 수치 산출」(이슈 #50)이 실행별 실패 기록을 근거로 씀.
- 바꾼 것:
  - [원본 보관과 수집·파싱 실패 처리 규칙](docs/storage-and-failure-rules.md): EXTRACT 실행이 `runs/{run_id}/extraction_attempts.jsonl`에 추출 시도 1건당 1줄을 씀. 칼럼, 건너뛴 파일(`SKIPPED_EXISTING_OK`)도 기록, 실패율은 이 파일에서 센다는 규칙을 「추출 실패와 절 품질」에 추가. 「파일 경로」 목록, 「버전·중복·재추출」 3번, 「실행 폴더 불변」 목록에 같은 파일을 넣음.
  - [데이터 테이블·ERD 설계](docs/data-model.md): 미결 「실행별 추출 시도·상태 이력」 행을 지움. `file_extraction` 상태 칼럼 설명을 「파일 × 파서 버전의 현재 상태」로 고치고 시도 이력 위치를 적음.
  - [schema.dbml](docs/schema.dbml): `file_extraction` Note에 시도 이력 위치 한 문장 추가.
- 데이터 엔지니어링·인프라(주영) 리뷰 2번 후반 반영(10월 7일 반영에서 누락): [schema.dbml](docs/schema.dbml) `source_watermark` Note의 갱신 순서를 「적재 순서」에 맞춤. 이전 Note는 「원본 저장 → 수집 시도 기록」 순서였고 워터마크 전진이 별도 트랜잭션이라는 점이 없었음. 규칙(시도 기록 먼저, 결과는 나중에 갱신)을 유지함(PM(대현) 10월 9일 결정). 이유: 요청·저장 도중 프로세스가 끝나도(EC2 예산 자동 중지, 메모리 부족 등) 「시작했으나 결과 없음」 행이 남아 재시도 대상과 실패율 분모로 잡힘.
- 데이터 엔지니어링·인프라(주영) 리뷰 4번 반영: 주영이 데이터 처리 요구 명세([PR #49](https://github.com/BOAZ-Signal-Team-26/signal-pipeline/pull/49) 8절)에 적은 룩백 재조회 방식과 소스별 구간 완전성 검증을 [원본 보관 규칙](docs/storage-and-failure-rules.md) 「재시도와 워터마크」에 옮김(룩백 규칙 1항목, 소스 표에 「구간 완전성 검증」 열). 미결은 룩백 일수 확정, KRX 휴장일 0행 확인 방법, DART 건수 대조 구현으로 좁힘. data-model.md 미결 행과 schema.dbml `source_watermark` Note의 「미결」 표현도 맞춤.
- 데이터 엔지니어링·인프라(주영) 리뷰 3번 반영(PM(대현) 10월 9일 결정): `llm_field_extraction.input_sha256`(NOT NULL) 추가, 재호출 생략 조회 인덱스 (document_id, field_name, input_sha256, prompt_sha256) 추가. 입력 정본은 `request.json`의 문서 텍스트와 `inputs` 목록. (raw_object_id, parser_version) 필수 안은 채택하지 않음(문서 단위 추출이라 파일 여러 개를 한 행에 담을 수 없고, 보낸 텍스트가 절 일부·전처리 결과일 수 있음). 해시 규칙(UTF-8/LF, 절 구분 빈 줄), 재호출 생략 조건, 적재 검증을 [원본 보관 규칙](docs/storage-and-failure-rules.md) 「LLM 호출 저장」에 확정하고 미결 「재호출 생략 규칙」 행을 두 문서에서 지움. [스키마 명세](docs/schema-catalog.md), [데이터 테이블·ERD 설계](docs/data-model.md) 표 설명과 적재 검증 15, [3단계 입출력 Schema 설계 입력](docs/io-schema.md) 맞춤.
- 결정 상태 정정: [데이터 테이블·ERD 설계](docs/data-model.md) 「v2.2」 결정 상태 표에 C(펀드 관측치 표 없음)의 10월 8일 PM(대현) 확정을 반영(데이터 사이언스(다빈) 이의 확인 대기). 상단 상태 표의 「10월 4일 판단 항목 3건」을 실제 나열 수와 같은 4건으로 고침.
- 위험등급 1·3 확정 반영: 10월 7일 10차 미팅에서 결정 완료된 펀드 대표 위험등급 칼럼(`fund_group.representative_risk_grade`와 근거 칼럼 2개, `risk_grade_source_enum`)과 문서 작성기준일(`document.report_base_date`)을 [데이터 테이블·ERD 설계](docs/data-model.md) 결정 상태 표·표 목록·미결, [schema.dbml](docs/schema.dbml) note, [스키마 명세](docs/schema-catalog.md)에서 「결정 대기」에서 「확정」으로 옮김. 10월 4일 판단 항목 중 결정 대기는 클래스 등급 불일치 기록(위험등급 2)과 간이 대표 역할 2건. PR #41과 표현을 맞춤.
- 대시보드 연결과 맞춤(signal-infra PR #28 검토): `documents.parquet`를 `runs/`로 옮기면서 `exports/`만 읽는 대시보드가 문서 정보를 읽을 수 없게 됨. 채점 실행 마지막 단계에서 `exports/runs/{score_run_id}/dashboard_documents.parquet`(대시보드 전용 내보내기)를 쓰도록 「파일 경로」·`exports/` 설명에 추가하고, 담을 칼럼은 미결로 둠. `extraction_attempts.jsonl`은 실행이 끝날 때 한 번 올리도록 명시(`runs/` 조건부 쓰기와 충돌 방지).
- 구현과의 차이(기록만): PR #47 크롤러는 원본 파일을 저장한 뒤 `attempts.jsonl`에 결과까지 한 줄로 씀(시작 행 없음). 실패 요청은 기록되고 워터마크 전진 조건은 규칙과 같아 데이터 누락은 없음. 도중 종료된 시도만 기록되지 않음. DB 적재 구현(쉬는 기간, 10월 15일~28일) 때 「적재 순서」대로 시작 행 INSERT 뒤 결과 UPDATE로 맞춤.
- 바꾸지 않은 것: 표·관계·enum 수(표 17, 관계 42, enum 26). 칼럼은 235 → 236(`input_sha256`). `file_extraction`의 FAILED·PARTIAL 덮어쓰기 규칙. 「적재 순서」 본문. 리뷰 3번(LLM 추출 입력 특정, `input_sha256`)은 LLM 추출 시작일이 쉬는 기간(10월 15일~28일) 뒤로 바뀌어 그때까지 미결로 둠.
- 검증: `@dbml/core` 파서 표 17·관계 42·enum 26 통과. 스키마 명세 칼럼 236개가 DBML과 같음. `git diff --check` 통과.

## 2026-10-09 — 펀드 대표 위험등급 칼럼 표기를 ERD v2.2에 맞춤

- [스키마 명세](docs/schema-catalog.md) `product.risk_grade` 설명과 [데이터 테이블·ERD 설계](docs/data-model.md) 「v2.2」 판단 항목의 「대표 등급 칼럼은 현재 스키마에 없음, 결정 대기」를 ERD v2.2(PR #43)의 `fund_group.representative_risk_grade`와 근거 칼럼 2개로 고침. 10월 7일 10차 미팅에서 확정됨.
- 같은 문서 「미결」 표에서 펀드 대표 위험등급 칼럼과 작성기준일 칼럼을 빼고 확정 사실을 적음(CodeRabbit 지적, 10월 7일 10차 미팅에서 위험등급 1·3 결정 완료).
- 바꾸지 않은 것: 클래스 등급 불일치 기록 위치(v2.2 결정 대기), 대표 등급 출처·기준 시점 규칙, DBML(칼럼 추가는 PR #43).

## 2026-10-08 — 분석·리서치 10월 7일 조사 반영, PM 결정 기록, 칼럼 값 유형 표시

- 기준: 분석·리서치(민석) 10월 7일 조사(Notion 「금소법 19조 점검표」, 「설명서와 DART 투자설명서 대응관계」, 「고지 충실도의 기준과 검증 자료」, 「위험등급 산정 규칙」, 티켓 「설명의무 누락 검출 점검표 v0 확정」의 결과물)와 PM(대현) 10월 8일 지시.
- 10월 7일 조사 반영 4건(현재 설계와 어긋나지 않고 팀 결정이 따로 필요 없는 내용):
  - 고지 충실도 판정 기준: 9월 29일 결론(법 조문 = 기준, 제재문 = 검증 자료)이 맞다는 근거를 [점수 저장과 비교 모집단](docs/scoring-and-population.md) 「검증」에 보강. 판정 기준은 금소법 19조·시행령·감독규정, 해석 보조는 금융위 설명의무 가이드라인, 제재문·분쟁조정 결정문은 검증 자료로만 씀. 제재문 역할의 「확인대기」 표시를 지움.
  - 측정 범위의 한계: 금소법 설명서와 투자설명서는 같은 문서가 아니며 공모펀드는 설명서의 상품정보 부분을 투자설명서로 대신 판정함. 대신 판정할 수 있는 범위와 없는 범위를 같은 문서 「고지 항목 판정」에 신설한 절에 적고, [설계 문서 안내](docs/README.md) 「한 줄 정의」에서 링크. 프로젝트 정의는 바꾸지 않음.
  - 금소법 19조 대응표 10개 묶음의 처리 결과(판정 대상·이관·범위 밖·해당없음·적용 대상 필터)와 청약철회(대리판정 불가), 19조 ③항(점검표 전체의 법적 근거)을 같은 문서에 신설한 절에 적음.
  - 위험등급: [데이터 테이블·ERD 설계](docs/data-model.md) 위험등급 설명에 현재 방침(운용사 공시 등급 사용, 다시 매기지 않음, 판매사 등급 미사용, 산정 주체 칼럼 없음)이 10월 7일 조사와 같다는 근거 한 줄 추가.
- PM 결정 기록 3건(10월 7일 제안 검토 후 기존 설계 유지, 10월 8일 PM(대현) 결정):
  - 고지 항목 판정값 4종(MET / UNMET / NOT_APPLICABLE / UNDETERMINED) 유지, 「불확실」 값 추가 안 함. 임계값 근처 판정은 판정 불가로 두고 사람이 검토. 위치: 점수 저장과 비교 모집단 「결정 요약」.
  - CDI 축 1~3 원값은 문서 단위 직접 계산(10월 2일 변수표) 유지. 절 단위 원지표 저장 뒤 집계 방식 채택 안 함. 위치: 같은 표.
  - 근거 위치 형식 절 + 문자 범위(10월 3일 확정) 유지, 문장 테이블 신설 안 함. 위치: 데이터 테이블·ERD 설계 「결정 요약」.
  - 임베딩 유사도 판정 방식은 별도 티켓 「고지 점검 임베딩 유사도 판정 방식 검증 계획 수립」(기한 10월 14일)에서 다룬다는 한 줄을 점수 저장과 비교 모집단 「결정 요약」 아래에 둠.
- 위험등급 산정 요소값 자리: llm_field_extraction은 필드마다 한 행(field_name 값)이라 DBML을 바꾸지 않고 예약 필드 이름 2개(`risk_grade_basis` 산정 기준, `risk_grade_measure` 측정값)를 문서에만 정의. 예약, 추출 미실시. 10월 21일 100건 비용 실측 뒤 추출 여부 결정(PM(대현) 10월 8일). 위치: 데이터 테이블·ERD 설계 「product / fund_group」 risk_grade, [3단계 입출력 Schema 설계 입력](docs/io-schema.md) 「LLM 추출 결과 JSON 요구」. 9월 14일 「요소별 값 저장 채택 안 함」 판정([초기 소스 확인](docs/records/phase1-erd/initial-source-checks.md) 「네 충돌의 판정」 2번) 옆에 10월 8일 변경(자리만 둠)을 적음.
- 칼럼 값 유형 표시: [스키마 명세](docs/schema-catalog.md)의 표 17개, 칼럼 235개에 「값 유형」 열 추가(원본값 / 판정값 / 계산값 / 외부값 / 관리값). 문서 상단 「값 유형 범례」에 다섯 값의 정의. DB 칼럼은 추가하지 않음.
- 검증: schema.dbml 변경 없음(파서 재실행 불필요). 스키마 명세의 표·칼럼 이름이 DBML과 같음(표 17, 칼럼 235). `git diff --check` 통과.
- 바꾸지 않은 것과 이유:
  - 결정 대기 F(정규 절 분류 값 규칙 안 「제1·2·3·5부는 부·절 번호, 제4부는 소분류명」): 반영하지 않음. PM 결정 전이라 data-model.md·schema.dbml·스키마 명세·DART 절 분할·설계 문서 안내의 해당 문구를 이전 상태(「값 규칙은 결정 대기 F」)로 유지.
  - 분쟁조정 필터 날짜를 게시일에서 가입일로 바꾸는 안: 현재 설계(게시일)를 바꾸는 제안이고 담을 칼럼이 없음. PM 결정 필요.
  - 점검표 세부 판정 항목(판정 대상 항목 수, 등급 산정 근거 항목의 판정 목록, 제2부 10절 라목 위치, 11절 판정 범위): 원천끼리 맞지 않거나 저장소에 근거가 없어 티켓에서 확인 중.
  - 표·관계·enum 수, 칼럼 구성, DBML.
- 수행하지 않은 것: 푸시, Notion 동기화, 위험등급 요소값 추출.

## 2026-10-07 — ERD v2.2 PR 리뷰 반영: 채점 입력 위치와 워터마크 시작일

- 데이터 처리 요구 명세(PR #49) 결정 반영: `documents.parquet`·`excluded.parquet`를 `exports/runs/`에서 실행 폴더 `runs/{score_run_id}/`로 옮김. `exports/`에는 채점 결과만 둠. 채점 입력 파일은 실행 시작 때 한 번 쓰고 바꾸지 않으며, 실패한 채점 실행은 새 score_run_id로 다시 돌림([원본 보관 규칙](docs/storage-and-failure-rules.md) 「실행 폴더 불변」「적재 순서」).
- run_id 설명에서 같은 실행 안의 요청 재시도(유지)와 채점 재실행(새 run_id)을 구분.
- 데이터 엔지니어링·인프라(주영) 리뷰 2번 반영: `covered_from`을 누적 구간의 시작일(첫 실행 시작일, 바꾸지 않음, 룩백 하한)로 확정.
- CodeRabbit 지적 반영: v1 → v2 이관을 (section, 지표) 단위로 바꾸고 score_type → metric_key·assessor_key 대응표를 먼저 만들도록 명시([데이터 테이블·ERD 설계](docs/data-model.md) 「v1 → v2 이관 절차」).
- 바꾸지 않은 것: 표 17·관계 42·enum 26, 칼럼 구성. 리뷰 1번(실행별 추출 시도 기록)·3번(LLM 추출 입력 특정)은 이번에 정하지 않음(10월 14일·15일 전 결정).

## 2026-10-07 — DART 투자설명서 크롤러 1차 (#45)

- 범위: OPEN DART 목록(`list.json`, `pblntf_ty=G`)에서 report_nm으로 투자설명서(정정본 포함)를 골라 표지 XML(`document.xml`)·뷰어 트리(`main.do`)·뷰어 표지(`viewer.do`)·본문 PDF(`download.do`)를 받는다. 증권신고서·일괄신고서는 건수만 세고 받지 않는다(목록 응답 원본에는 남음)
- 공통 모듈(`src/signal_pipeline/common/`)
  - `http.py`: httpx 클라이언트. 간격 1초·동시 1개, 타임아웃·5xx는 최초 1회 + 재시도 최대 5회(1·2·4·8·16초), 401·403·429는 재시도 없음, 결과를 `attempt_outcome_enum` 6종으로 분류, 기록에서 인증 인자 제외
  - `storage.py`: 10월 4일 확정 경로(PR #43) `raw/{source}/{원천 키}/{file_role}__v{n}.{ext}` + `.meta.json`. 원천 키 인코딩(`/`·`~`·`%`·제어 문자만, 200바이트 초과 시 `-h` + SHA-256 앞 12자), 같은 바이트면 새 판을 만들지 않음, `.meta.json`을 먼저 쓰고 원본을 나중에 씀
  - `runlog.py`: `runs/{run_id}/run.json`(`pipeline_run` 칼럼), `attempts.jsonl`(`collection_attempt`, 시도 1번 = 1줄), `raw_objects.jsonl`(종료 시 `input_manifest`). DB 가동 전이라 `document_id`는 접수번호, `raw_object_id`는 `storage_path`로 대신함
  - `state.py`: 접수일 하루 단위 워터마크. 그날을 빠짐없이 받았을 때만 전진, 다음 실행은 워터마크 − 룩백 3일(잠정)부터. 룩백은 첫 실행 시작일보다 앞으로 가지 않음
- 결정: 저장 위치는 환경변수 `RAW_ROOT`(`.env.example`에 항목 추가), run_id는 `extract-{UTC 시각}-{임의 4자}`, User-Agent는 프로젝트명 + 저장소 주소, `document.xml` 014(파일 없음)는 `PERMANENT_FAILED`로 기록하고 그날 완료를 막지 않음
- 제안(확인 필요): DART 목록 응답 경로 `raw/dart/_list/{접수일}/page-NNNN__v{n}.json`. PR #43에 DART 목록 예시가 없어 스냅숏형 소스(`data_go_fund`) 모양을 따름
- 10월 4일 실호출 확인: 증권신고서·일괄신고서는 본문 PDF가 없고 본문이 절마다 HTML 노드로 나뉨, `document.xml`은 014. 시험 실행에서 신고서 요청이 전체의 약 절반이라 수집 대상에서 제외(10월 5일)
- 수집 결과(10월 5일, `--from 2026-09-01 --max-pdf 500`): 본문 PDF 500건(810MB, 평균 1.62MB, 모두 `%PDF-` 확인), 접수일 9월 1일~29일 완료·워터마크 9월 29일, 요청 2,552번, 61분. 결과 분류 SUCCESS 2,384·PERMANENT_FAILED 146·EMPTY 10. 투자설명서 503건 중 `document.xml` 014가 146건(29%). 표지·본문 노드 없음 3건. 다운로드 타임아웃 12번은 재시도로 모두 성공
- 경로 변경(10월 5일): 수집분 1,884개를 옛 경로(수집일·해시 폴더)에서 새 경로로 옮김(바이트 그대로, SHA-256 대조 일치). 실행 기록의 `storage_path`를 고치고 대응표 `runs/_path_migration_20261005.tsv`를 남김
- 검증: pytest 40개 통과(재시도·분류·인증값 제외, 경로·원천 키 인코딩·판 번호, 실행 기록·워터마크·룩백, report_nm 분류·트리 파싱·노드 찾기·PDF 링크), `ruff format`·`ruff check` 통과. 경로 변경 뒤 같은 명령을 다시 실행해 신규 0건·건너뜀 50건·요청 4번 확인(9월 26일~29일)
- PR #47 리뷰 반영(10월 7일): 목록 조회 실패를 실행 요약 `list_failures`에 기록하고 하나라도 있으면 실행을 `FAILED`·종료 코드 1로 끝냄. 인증 키(`crtfc_key` 등)를 담은 요청만 리다이렉트를 따르지 않음(3xx는 `PERMANENT_FAILED`). 테스트 2개 추가해 pytest 42개 통과, 실제 목록 API 1회 호출로 정상 응답 확인. 문서 단위 재시도 실패로 미완료가 된 날은 아직 실행 상태에 반영하지 않음
- 수행하지 않은 것: 문서 반영(`data-sources.md`에 신고서 구조·OPEN DART status 코드표, ERD `file_role_enum`에 `viewer_tree` 추가)은 PM 검토 뒤로 미룸. S3 저장(`RAW_ROOT`가 로컬 폴더), DB 기록(`collection_attempt`·`source_watermark`), 공공데이터포털·KRX 수집(2차), 절 단위 분할, CI에 pytest 추가

## 2026-10-06 — KRX 대응표 정본만 유지

- KRX ETF 1,167건 대응표의 중간 산출물 9개(초기 감사표·요약, 중복·기타 후보표, 229건 재대조 CSV, 40건 표본 목록, 생성 스크립트 3개)를 저장소에서 제거. 정본 `research/samples/krx_link_review_v2.csv`와 근거표 `krx_issuer_review.csv`, 재대조 스크립트 `rematch_krx_unmatched.py`만 유지. 229건 재대조의 행별 메모는 정본의 `review_note` 열에 합침. 제거 파일은 git 이력에 보존.

## 2026-10-04 — 리뷰 지적 반영과 S3 세부 규칙 확정

- 위험등급 규칙 PR의 CodeRabbit 지적 2건 반영: 법적 근거와 10월 4일 PM 결정 분리, 클래스 등급과 펀드 대표 등급 구분 명시.
- ERD v2.2 PR의 지적 11건 중 10건 반영, 1건은 미결로 이관: 대표 등급 근거 문서가 같은 펀드의 대표 문서인지 적재 검증에 추가, 이관 3단계에서 제거된 키 사용 중단, B11 근거 형식 정리, 텍스트·절 재사용 경로에서도 LLM 추출 단계 연결, 타입 표기 4곳, 본문 추출 실패의 파트 B 전파, 스냅숏 페이지 파일 버전 경로, 원천 키 폴더 = 문서 키, 스크립트 인코딩·접미사 처리. 실행별 추출 시도 이력 보존 방법은 [데이터 테이블·ERD 설계](docs/data-model.md) 「미결」에 추가(주영, 10월 7일).
- S3 세부 4건 중 3건 확정: 스냅숏 수명 주기는 생성 30일 뒤 날짜 기준, 퍼센트 인코딩은 `/`·`~`·`%`·제어 문자만(한글 그대로)·200바이트 초과는 `-h` + SHA-256 앞 12자, 같은 기준일 재수집은 `r2/` 폴더. `.meta.json` 유무는 미결 유지.

## 2026-10-04 — KRX 데이터 보관 정책 3건 초안 (PM, 마감 10월 7일)

- 소스 이름 `krx_etf_daily`, 일별 파일 프로젝트 종료까지 보관(삭제 없음, 10년 소급 조회 가능)을 [원본 보관 규칙](docs/storage-and-failure-rules.md) 「KRX 데이터 보관」에 정리.
- KRX 매칭 실패 229건을 공공데이터포털 전체 목록과 재대조. 규칙 4개(괄호 표기 제거, 브랜드 개명 4건, 환헤지 표기, `TR`→`Total Return`)로 149건 자동 연결, 70건은 PM(대현) 확인 후 연결, 10건은 보류. 보류였던 38건을 같은 발행사의 포털 상품과 다시 대조해 28건을 확정함(포털이 이름을 다르게 쓴 경우: 단어 순서, 생략, 영어 표기). 확정 근거는 같은 발행사 내 후보 1개, 설정일과 KRX 종목 코드 순서의 일치, 일부는 웹 확인이며 행마다 `krx_unmatched_rematch.csv`의 `메모`에 구분해 적음. 처음에는 이름이 그대로 들어 있는지만 보고 「포털에 없다」고 판단했으나 틀렸음([매칭 규칙](docs/matching-rules.md) 「KRX 매칭 실패 처리」). 처음에는 `TR`을 떼고 대조해 9건을 `TR`이 아닌 ETF에 잘못 연결했고, 같은 날 발견해 고침. 환헤지 표기 점검을 후보가 1개일 때도 적용하지 않아 `PLUS 미국S&P500(H)`(환헤지)를 환노출형 펀드에 잘못 연결한 것도 같은 날 외부 검토에서 발견해 보류로 바꿈. 결과 `research/samples/krx_unmatched_rematch.csv`(사람이 확정한 판단도 이 파일 하나에 남기고, 입력용 CSV 2개는 이 파일에 합쳐 없앰), 스크립트 `research/scripts/rematch_krx_unmatched.py`. 상품 코드(ISIN)로 검증할 수 있는지 확인했으나 포털 필드에 KRX 코드가 없어 불가, 브랜드와 운용사 코드 교차 확인(187/191 일치(이후 재검토로 연결이 늘어 건수는 바뀜), 어긋난 4건은 미래에셋 옛 코드 225)으로 대신함.
- [2단계 입력](docs/pipeline-flow.md) 미결 2행 갱신(229건은 팀 확인 대기, 적재 주기는 주영 유지).

## 2026-10-04 — 운용사 연결 순서 결정 (ERD v2.2 수정 12)

- 결정(PM(대현) 승인): 운용사 연결은 금투협 공시 목록의 운용사 코드를 1단계, 표준코드 자리 + 대응표를 2단계로 함. 펀드·ETF 공통. KR5 체계 미결 해소.
- 근거: KR5 체계 표준코드의 운용사 자리는 펀드명과 일치 약 57%(K55 약 91%). 공시 목록 조회로 KR5 ETF 운용사가 현재 운용사로 나옴(대응표에 없는 225 포함).
- [schema.dbml](docs/schema.dbml)·[스키마 명세](docs/schema-catalog.md)·[데이터 테이블·ERD 설계](docs/data-model.md): distributor.kofia_disclosure_company_code 추가. 표 17·관계 42·enum 26 그대로.
- [매칭 규칙](docs/matching-rules.md) 「운용사 연결 순서」 신설, 미결 KR5 행 삭제. [운용사 코드 대조 기록](docs/records/phase1-erd/manager-code-check.md)에 근거 추가.

## 2026-10-04 — 대응표에 없는 운용사 코드 7종 정리

- 공공데이터포털 펀드상품기본정보 전체(183,724행)를 받아 K55 체계 운용사 코드 100종을 금투협 운용사 대응표와 대조. 대응표에 없는 코드 7종(113행)을 확인.
- [매칭 규칙](docs/matching-rules.md) 「대응표에 없는 운용사 코드」 절 신설: 237은 한화자산운용(213) 별칭 코드로 연결(금투협 공시 목록 조회로 확인, 운용사 코드 A01021), 보험사 4종·증권사 1종·사모 1종은 Phase 1 대상 아님. 대응표에 없는 코드는 `match_failure`에 `NO_CANDIDATE`로 기록.
- [데이터 테이블·ERD 설계](docs/data-model.md), [데이터 소스 수집 명세](docs/data-sources.md), [schema.dbml](docs/schema.dbml)의 「확인 대기」 문구를 위 절 참조로 변경. KR5 체계 상품(ETF 포함)의 운용사 연결 방법을 미결에 추가.

## 2026-10-04 — S3 트리 확정 반영

- 기준: PM(대현) 승인 S3 트리 확정안. 같은 내용을 signal-infra 저장소 `docs/storage-design.md` 3.2절에도 반영.
- [원본 보관과 수집·파싱 실패 처리 규칙](docs/storage-and-failure-rules.md): raw 경로를 `raw/{source}/{원천 키}/{file_role}__v{n}.{ext}`로 변경(수집일·해시 폴더 폐지, 스냅숏형 API만 기준일 폴더), 소스별 실제 모양 예시, 「바꾼 이유」, API 스냅숏 저장 단위(`page-NNNN.json` + `_complete.json`), raw 압축 안 함, 고아 객체 정책, `derived/` 파일 2개와 파서 버전 형식, `runs/…/llm`, `assets/`, `eval/`, `exports/`, `backups/` 경로, 「적재 순서」 절 신설.
- [schema.dbml](docs/schema.dbml)·[스키마 명세](docs/schema-catalog.md): document.source 소스 7개, raw_object.storage_path 경로 형식, llm_field_extraction.response_sha256 칼럼 추가와 raw_response_path 설명. 표·관계·enum 수는 그대로(17·42·26).
- [데이터 테이블·ERD 설계](docs/data-model.md) 「v2.2」: 수정 11 추가, 표 목록 문구. [데이터 소스 수집 명세](docs/data-sources.md): 저장 소스 이름 표(`data_go_fund`, `krx_etf_daily`).
- 새로 남긴 미결: 스냅숏 객체의 meta.json 유무와 재수집 파일명, 퍼센트 인코딩 범위·해시 접미사 형식, LLM 재호출 생략 규칙(기존 유지), 평가 자료 DB 쪽 접근 분리.
- 수행하지 않은 것: 커밋·푸시, Notion 동기화.

## 2026-10-04 — ERD v2.2 반영 (이슈 #42)

- 기준: 9월 30일 재검토 확정안. 수정 1~9와 B11 안 1은 10월 3일 팀 채널에서 이의 없이 확정, 수정 10은 9차 미팅(9월 30일) 확정. 결정 대기 A(병합)·C(펀드 관측치 표 없음)·E(코드 체계별 두 칼럼)와 10월 4일 판단 항목 3건(펀드 대표 위험등급 칼럼, 클래스 등급 불일치 기록, 문서 작성기준일)은 기본값으로 반영하고 「결정 대기」로 표시했다.
- [schema.dbml](docs/schema.dbml): 표 20 → 17, 관계 47 → 42, enum 30 → 26. 채점·평가 표 4개 연기, analysis_target을 score에 병합, file_extraction·section 키를 원본 파일 × 파서 버전으로 변경, llm_field_extraction·source_watermark 추가, 채울 수 없는 칼럼 5개 제거, 정규 절 분류·작성기준일·펀드 대표 위험등급 칼럼 추가.
- 문서: [데이터 테이블·ERD 설계](docs/data-model.md)에 「v2.2」 절(변경표, 결정 대기와 반대 결정 시 범위)과 「예약 계약(승인 뒤 추가)」 신설, 표 목록·ERD(관계선 42개)·미결·결정 표 갱신. [스키마 명세](docs/schema-catalog.md)는 DBML과 칼럼 단위로 맞춤. [원본 보관과 수집·파싱 실패 처리 규칙](docs/storage-and-failure-rules.md)(derived 경로, 재추출 규칙, 워터마크), [매칭 규칙](docs/matching-rules.md)(코드 체계 분기), [DART 절 분할](docs/records/phase1-erd/dart-section-split.md)(제4부 절 구성 실측), [데이터 소스 수집 명세](docs/data-sources.md), [2단계 입력](docs/pipeline-flow.md), [점수 저장과 비교 모집단](docs/scoring-and-population.md), [3단계 입력](docs/io-schema.md), [ERD 설계 변천과 검토 기록](docs/records/phase1-erd/design-review-history.md), 두 README 맞춤.
- 검증: `@dbml/core` 파싱, 모든 FK 부모 칼럼의 PK/UNIQUE 확인, PostgreSQL 내보내기 성공, 스키마 명세와 DBML 칼럼 대조, Mermaid 관계선 수와 DBML 관계 수 일치.
- 새로 남긴 미결: 판매 중 여부의 판단 근거, 정규 절 분류 값 규칙(F), LLM 6필드 추출 표의 문서/파일 단위, 문서쌍 지표의 입력 저장 방식, selection manifest 위치, 워터마크 검증 방법.
- 수행하지 않은 것: 커밋·푸시, Notion 동기화.

## 2026-10-04 — 펀드 위험등급 처리 규칙 반영

- 기준: Notion 9차 미팅 하위 페이지 「펀드 위험등급 처리 규칙 근거(10/3과제)」(데이터 사이언스(다빈)). PM이 제안대로 채택했다.
- [데이터 테이블·ERD 설계](docs/data-model.md) 「상품과 법인」: 종류형 펀드 등급 1개 원칙, 대표 등급 출처(간이 표제, 없으면 투자설명서 표지), 작성기준일 시점 기준, 클래스 등급 불일치는 확인 대상, 판매사 자체 등급 미사용, 모자형·재간접 처리, 외국 엄브렐러 펀드 제외. 9차 미팅 결과 표의 「확인대기」 해소. v2.2 판단 항목에 펀드 대표 위험등급 칼럼과 불일치 기록 위치 추가.
- [스키마 명세](docs/schema-catalog.md) risk_grade 행, [점수 저장과 비교 모집단](docs/scoring-and-population.md) 「층화와 결측」에 같은 규칙 반영.
- PM 결정 2건(다빈 제안에 없던 것): 간이가 없는 펀드는 투자설명서 표지 등급, 외국 엄브렐러 펀드는 Phase 1 제외.
- 수행하지 않은 것: DBML 변경, 클래스 간 등급 차이 건수 확인(다빈, 10-08).

## 2026-10-04 — 10-02 CDI 4축 변수표 반영

- 기준: Notion 「CDI 4축 변수표 (10/2)」(데이터 사이언스(다빈)). 9차 미팅(09-30) 회의록과 dev 브랜치 문서를 대조한 뒤, 변수표를 지표 구성의 기준으로 삼고 설계 문서를 맞췄다.
- [점수 저장과 비교 모집단](docs/scoring-and-population.md): 계산 단위를 「절 채점, 문서 = f(절)」에서 「문서 단위 직접 계산, 절은 위치용」으로 변경. 지표 구성 표, 작성기준 항목 점검의 파트 A 옆 출력, 축 안 결측 규칙, 요약 비교 Phase 2, 추가 버전 자산(형태소 분석기·작성기준 판 등), 사전 구성(문서 내 용어 제외), 미결 갱신(가중치 기한 11-12, 파일럿 확인 3건, 간이 입력 경로, 표 분리 방법). 축 3 정의는 변수표를 따르기로 PM 결정, 9차 회의록의 「중요 조항의 문서 내 상대 위치」는 쓰지 않음.
- [데이터 테이블·ERD 설계](docs/data-model.md): 두 파트 저장 계약에 작성기준 항목 점검 행 추가. 「10-02 변수표가 ERD에 주는 영향」 절 신설(SECTION score 보류, 문서쌍 Phase 2와 결정 대기 항목 A의 관계, 작성기준일·작성기준 판·표 영역 저장 필요). DBML은 바꾸지 않았다.
- [3단계 입출력 Schema 설계 입력](docs/io-schema.md): 가중치 기한 문구, 축 판정 불가 전파, 작성기준 항목 점검 출력 요구와 envelope 제안 블록 추가.
- [2단계 데이터 파이프라인 Flow 설계 입력](docs/pipeline-flow.md): 4단계 상자를 문서 단위 채점으로 수정, 파트 A 옆 작성기준 항목 점검 표시.
- PM 확정(10-04): 3-1a 파트 A 옆 출력과 3-5 Phase 2 이동(변수표 제안) 승인. 층당 고유 fund_key 30개 이상·층 병합 없음(8차 미팅 기준) 확정.
- 변수표 재검토(데이터 사이언스·데이터 엔지니어링) 반영: 펀드당 대표 문서를 역할별 하나씩(투자설명서·간이)으로 변경(PM 확정), 입력 추출 실패 결과 상태·사유 코드 표 추가, 미분류 단어 기록 위치 추가(2-1 분모 포함·분자 제외는 09-30 다빈 계산 계획 기준), 사전 확장 미결을 다빈 계획(「용어의 정의」 10건 확인, 10-07)으로 갱신, 미결 표에 주영 확인 2건(부·절 제목 위치 추출, 글꼴 굵기·색 추출) 추가, 대표 문서 우선순위 기한을 10-07로 갱신.
- 10-04 다빈 제안 반영(PM 승인): 파일럿 전 파트 B = 축 1·2(가중치 출발점 각 1/2), 투자설명서 3-1b-① 위치 준수는 파트 A 옆 작성기준 항목 점검으로, 3-1b-② 순서 일치도는 메모만, 축 3은 파일럿 뒤 3-2·3-3으로 재도입. 파트 B는 축 구성별 지표 버전으로 분리하고 공식 run에는 한 버전만. 출력의 축 3은 `NOT_IN_VERSION`(제안). 데이터 사이언스·데이터 엔지니어링·데이터베이스 검토로 DBML 변경 불필요 확인. 함께 반영: 펀드 대표 문서 규칙(투자설명서 PRIMARY 1 + 간이 0~1), 축간 변환 기준집단과 층내 백분위 비교 집단 구분.
- 수행하지 않은 것: DBML 변경, 결정 대기 항목 A·B11 결정, Notion 변수표 페이지 댓글.

## 2026-09-23 — ERD v2 6관점 검토와 A 조치 반영 (v2.1)

- v2(20표)를 architect·data-engineer·data-scientist·platform-engineer·cloud-architect·backend-developer 6개 관점으로 검토해 [22](docs/records/phase1-erd/design-review-history.md)에 정리했다. 결론: 진단(19 R1/R3)은 맞고 처방이 과함. 표 수보다 run_id 결합과 DBML 밖 규칙 약 40개가 실제 비용.
- 조치를 A(팀 결정 없이 고칠 수 있는 명백한 결함, 즉시 반영)와 B(09-30 팀 결정 요청)로 나눴다. A만 반영했다.
- A 반영 파일: [schema.dbml](docs/schema.dbml)(run_kind/upstream_run_id/is_official/published_at, extraction_run_id, population_snapshot 유일키·중복 칼럼, enum 16개, metric_definition.direction), [20](docs/data-model.md)(A5 문구, v2.1 절), [21](docs/schema-catalog.md)(칼럼·키·enum·공개 식별자 규칙), [01](docs/data-model.md)(6절, ERD), [02](docs/storage-and-failure-rules.md)(경로 표), [gate-b/README](docs/pipeline-flow.md)(참조), README(관계 수).
- architect 에이전트가 1차 반영을 검증했다(A1~A6 정확, HIGH 1건: section_id를 run 무관 공개 ID로 분류한 오류). HIGH-1과 M-1~M-5·L-1~L-3을 2차 반영했다: extraction_run_id를 복합 FK로 upstream과 묶음, member.run_id 삭제, run 종류·기준일·공식 run 검증 목록을 20에 추가, 공개 식별자 표에서 section_id를 "(run_id, section_id) 쌍" 행으로 이동. 상세는 22 「검증 결과」.
- 검증(2차 반영 뒤): `@dbml/core` 파서 20개 표·47개 관계·enum 30개 통과, 모든 FK 부모 칼럼의 PK/UNIQUE 확인, PostgreSQL SQL 메모리 내보내기 성공, Mermaid 관계선 47개 일치, `git diff --check` 통과. 상태성 varchar 칼럼 잔여는 `score_dependency.input_role`(B1 보류 표) 하나.
- 커밋 63ed75e로 `origin/main`에 푸시했다(v2 + v2.1 함께).
- Notion 동기화(요약과 GitHub 링크만, 정본은 GitHub): 「데이터 테이블·ERD 설계」 산출물 페이지(상단 정본 안내 callout, pipeline_run 설명, 인수 체크, 검증 결과, 9절 v2.1 요약 신설 — 표별 상세 2·3·7절은 v2 스냅숏으로 두고 갱신하지 않음), 「Schema & Relation」 티켓(한 줄 요약, v2.1 요약, Mermaid의 pipeline_run·analysis_target·member 블록과 관계선, 검증, 남은 것, 인수 체크, 설계 문서 링크), 「파이프라인 Flow」 티켓(입력 표 20개·실행 모델·09-26 골든패스·경로 규약, 완료 조건의 run_id 항목, 선행 의존). 회의록 원문은 수정하지 않았다. 「9차 미팅 09-30」 페이지는 조회 결과에 삭제 표시가 있어 B 안건 추가를 보류했다.
- 수행하지 않은 것: B 조치(표 제외·artifact 표·평가 스키마 분리·서빙 계약·grader_key 등)는 09-30 결정 대기, 실제 DB 적용. 22의 행 수·작업량 추정치는 검증하지 않았다.

## 2026-09-23 — ERD v2 중단 작업 이어서 완료

- 재개 시 작업 트리에서 20개 표로 수정된 DBML, 01 본문, 20 재설계 문서를 확인했다. 이전 세션 대화 전체가 아닌 저장된 작업 기록과 파일을 기준으로 이어갔다.
- 01의 오래된 14개 표 그림을 20개 표·45개 FK 관계로 갱신했다. 복합 FK는 한 선으로 표시하고 nullable 관계를 반영했다.
- 누락된 [21 스키마 명세](docs/schema-catalog.md)를 DBML에서 생성했다. 전체 245개 칼럼과 PK/UNIQUE/FK·상태값을 담았다.
- README와 04 점수 정책을 v2에 맞췄다. 문서/쌍/펀드 점수, 원자값·축값·최종값의 개별 행, NULL 원점수와 결과 상태, 독립 정규화 상태를 반영했다. 18·19는 과거 검토 이력임을 표시했다.
- 검증: 실제 `@dbml/core` 파서 20개 표·45개 관계 통과, 모든 FK 부모 칼럼의 PK/UNIQUE 확인, DBML과 Mermaid의 테이블·관계·FK 칼럼 목록 일치, 관련 Markdown 상대 링크 32개 존재 확인, PostgreSQL SQL 메모리 내보내기 성공, `git diff --check` 통과.
- 검증은 논리 구조와 문서 일관성 범위다. Mermaid 이미지 렌더링, 조건부 적재 검증 구현, 실제 데이터 파일럿, 운영 DB 적용은 수행하지 않았다. SQL 내보내기는 DB 제품 선정이 아니다.
- 이번 재개에서는 Notion을 새로 조회하거나 수정하지 않았다. 20의 기존 조회 기록을 보존했으며 산식·배점·평가 프로토콜·물리 DB 결정은 미확정으로 유지한다. 커밋·푸시는 하지 않았다.

아래 기록은 v2 재설계 이전 검토 이력이다.

## 2026-09-23 — Notion 대조 및 미결정 사항을 포함한 ERD 재검토

### 요청과 기준

- 요청: 재설계된 ERD를 미완료 조사·미결정 사항까지 고려해 재검토하고, Notion 내용을 설계 문서에 반영. 이후 회의록의 미결정 항목에 대해서만 권고 방향 정리.
- 검토 시작 기준 커밋: `09650c6`.
- 기존 커밋 `fec9dbb`는 9→14개 표 재검토안, `09650c6`는 상대경로·자산 버전·예약 표 관련 보완이다. 두 커밋은 이번 작업 시작 시 이미 존재했다.
- 상세 검토: [19_pending_decisions_review.md](docs/records/phase1-erd/design-review-history.md).

### 확인한 Notion 자료

- [데이터 테이블·ERD](https://app.notion.com/p/3e0e1ac705058115b023e714be75b2c8): 최초 조회는 이전 9개 표 본문을 반환. 검색 결과와 대조한 뒤 URL 재조회로 14개 표와 Mermaid 반영 확인. 확인한 편집시각은 `2026-09-22T15:30:30.986Z`.
- [8차 미팅 09-23](https://app.notion.com/p/3e3e1ac7050581929ac1defef0e90b7e): 안건 사전 정리 상태. 계산 단위·배점·분모·검증 조건 등 미결 항목 확인.
- [9차 미팅 09-30](https://app.notion.com/p/3e3e1ac705058124ae0ad164ff707615): 점검표의 법적 적용, 후보 절, 분모·판정 규칙 미결 확인.
- [CDI 변수표](https://app.notion.com/p/3d6e1ac7050581568e30e53cb38f56a7), [산출 단위](https://app.notion.com/p/3d6e1ac7050581d3a541d488e1b0f3ce), [참고문헌](https://app.notion.com/p/3e1e1ac7050581b8b8cee9281c108348), [CDI 초안](https://app.notion.com/p/3d6e1ac70505806f96eac8145e3c95a1).
- [저장소 구성](https://app.notion.com/p/3e2e1ac70505818cbf66d63c9b45e782): 저장소 3개 결정과 실제 개명·이관·권한 설정 작업을 구분.
- [파이프라인 Flow](https://app.notion.com/p/3e1e1ac7050581f5b9e4c3331a1f17b1): 입력 설명에 기존 9개 표 표현이 남아 있음.

조회본 기준으로 기록했다. 이후 회의 결과나 팀원 조사 변경 시 다시 대조해야 한다. 마지막 회의록 재조회 시도는 도구 오류로 실패했으며, 권고는 같은 작업 중 앞서 성공적으로 읽은 본문에 근거한다.

### 수정한 문서

| 파일 | 반영 내용 |
|---|---|
| [19 재검토](docs/records/phase1-erd/design-review-history.md) | 근거·결정 상태, 설계 쟁점 7개, 미결 항목별 권고, Notion 동기화 오류와 검증 결과 신설 |
| [18 기존 검토](docs/records/phase1-erd/design-review-history.md) | “예약 표 2개”를 “확장 영역 2개, 표 수 미정”으로 수정. score PK와 UNIQUE 구분 정정 |
| [01 논리 스키마](docs/data-model.md) | 미결정에 따라 기존 키·관계도 재검토할 수 있음을 명시하고 19 연결 |
| [04 점수 정책](docs/scoring-and-population.md) | 고지 충실도 점수화 방향 반영. 배점·분모·적용범위 미결, 계산 불가와 최종 문서 점수 저장 문제 명시 |
| [00 공유 전제](docs/README.md) | 과거 점수 적용범위와 최신 방향을 구분. 과거 라벨 계획을 검증 확정안으로 취급하지 않도록 보완 |
| [15 API 명세](docs/data-sources.md) | 고지 충실도의 오래된 필터 표현 정리, 법적 서류 대응·적용범위는 별도 미결로 유지 |
| [02 원본 보관](docs/storage-and-failure-rules.md) | RAW_ROOT의 공통 데이터 루트 의미와 파생 텍스트·manifest 상대경로 보완안 명시 |
| [schema.dbml](docs/schema.dbml) | 계산 불가 결과·구조 정보·파생 경로 관련 주석 보완. 표·칼럼·키·관계는 유지 |
| [README](README.md) | 최신 재검토 링크와 저장소 3개 구성 결정, 실제 이관 미완료 구분 |

### 주요 판단

1. 현행 논리안은 **14개 표·31개 관계**다. “14→16개로 끝남”은 확정할 수 없다. 문서/문서쌍 지표와 검증이라는 두 확장 영역의 입도·키·저장 계약부터 결정한다.
2. score의 PK는 `score_id`, `(run_id, section_id, score_type)`은 UNIQUE다. `section_id`와 `raw_score`가 NOT NULL이므로 문서 결과나 계산 불가 결과를 JSON 칸만으로 자동 수용할 수 없다.
3. 문서 최종 점수·백분위 저장, 평가 원응답, 여러 구간의 근거, 표·페이지 구조 보존은 미결이다. 파일 manifest와 관계형 저장을 요구에 맞게 비교한다.
4. 사용자가 확정했다고 알려준 사람·LLM 병행/사람 합친 안, 고지 충실도 점수화, 문서간 층내 백분위는 재논의하지 않았다. 관련 세부 조건만 권고했다.
5. 조회 회의록의 미체크 박스는 `10+7+7+8+4+3=39개`다. 이미 방향이 정해진 항목도 체크가 남아 있으므로 독립 미결 결정이 39개라고 단정하지 않는다.
6. 우선순위는 **계산 단위·필수 입력·분모·판정 불가 상태·저장 위치**다. 주영의 09-26 인계 초안에 함께 영향을 준다. 배점·임계값은 그 계약 안에서 버전 관리한다.

권고는 팀 승인된 결정이 아니다. 특히 정의어 2회 이하, 상호참조 감점, 요약 유사도, 축별 정규화·가중치는 파일럿과 합의가 필요하다.

### 검증 결과

- 실제 `@dbml/core` 파서 통과: 14개 표·31개 관계.
- HEAD 대비 칼럼·타입·PK/NOT NULL/UNIQUE 속성 동일 확인.
- DBML과 Mermaid 부모→자식 관계 목록(중복 포함) 일치.
- 당시 변경 Markdown과 19 문서의 상대 링크 24개 존재 확인.
- `git diff --check` 통과.

실제 DB 적용·CDI 계산·외부 대화형 ERD 렌더링은 수행하지 않았다. 이전 작업의 SQL 내보내기 검증과 이번 작업의 검증을 혼동하지 않는다.

### 완료 범위와 다음 작업

- 완료: Notion 조회·대조, 로컬 설계 문서 반영, 미결 항목 권고, 구조 일관성 검사, 본 작업 기록 작성.
- 이번 작업에서는 **Notion 원문 수정, 커밋·푸시, 저장소 개명·파일 이관을 수행하지 않았다.** 문서 변경은 작업 트리에 남아 있다.
- 다음: 회의 결과로 결정 상태를 갱신하고, 문서/문서쌍 관측값·평가 결과·계산 불가 상태 계약을 구체화한 뒤 ERD를 수정한다.
- Notion에는 남은 오류(파일 형식·고정 파일 수·PK 표현·표 수 단정·물리화 표현)와 Flow 티켓의 9개 표 설명을 동기화해야 한다. 외부 아티팩트의 실제 갱신 여부도 별도로 확인한다.
