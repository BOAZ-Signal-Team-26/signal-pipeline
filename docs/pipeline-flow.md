# 2단계 데이터 파이프라인 Flow 설계 입력

2단계 데이터 파이프라인 Flow 설계(기한 2026-09-30)의 Flow 다이어그램 초안과, 이어받는 결정 대기 항목, 선행 측정, 수집 일정 실측, 검토 의견.

## 상태

| 항목 | 값 |
|---|---|
| 설계 본문 | 초안 있음(2026-09-30, 「Flow 다이어그램 초안」 절). 4~6단계는 파트 A(고지 점검, 축 4 고지 충실도)·파트 B(읽기 난이도, 파일럿 전 축 1·2 합산)로 분리(09-29 팀 논의 결론, 9차 미팅(09-30) 확정). 결정 대기 A·C·D·G는 그림에 표시. 나머지 절은 입력 목록 |
| 기한 | 2026-09-30 |
| 입력 기준 | 현재 스키마·키·실행/모집단 계약은 [데이터 테이블·ERD 설계](data-model.md), [DBML](schema.dbml), [스키마 명세](schema-catalog.md) |
| 확정할 것 | 소스 4종 → 대시보드 흐름 다이어그램, DB·원문 저장소·Airflow 환경 |

## Flow 다이어그램 초안 (2026-09-30)

소스 4종에서 대시보드까지 한 장. 표 목록은 ERD v2.2(10월 4일 DBML 반영, 수정 1~9는 10월 3일 팀 채널 확정) 기준이며, 결정 대기 A·C·D·G는 그림에 `[결정 대기 X]`로 표시함. 결정이 나면 그 상자만 고침.

표시 규칙

- 실선: 확정된 흐름. 점선: 결정 대기 또는 뒤 단계
- `▶`: 완료 조건이 요구한 표시 지점(run_id 발급 2곳, `upstream_run_id` 참조, 비교 집단 생성, `is_official` 전환, `fund_key` 발급)
- 상자 안 표 이름은 [DBML](schema.dbml) 기준. `source_watermark`·`llm_field_extraction`은 ERD v2.2에서 추가한 표([ERD 재검토](records/phase1-erd/design-review-history.md) 수정 5)

```mermaid
flowchart TB
  subgraph S0["실행 시작"]
    A0["Airflow 스케줄<br/>주간 수집"] --> A1["pipeline_run 생성<br/>run_kind=EXTRACT<br/>▶ run_id 발급 지점 ①"]
  end
  subgraph S1["1. 수집: 소스 → 원본 파일"]
    A1 --> W["source_watermark<br/>소스별로 어디까지 받았는지 조회"]
    W --> C1["DART list.json<br/>report_nm으로 투자설명서 판별<br/>본문 PDF는 금투협 공시 첨부<br/>(이슈 #132)"]
    W --> C2["공공데이터포털<br/>펀드상품기본정보 전건"]
    W --> C3["KRX ETF 일별 목록"]
    W -.-> C4["금투협 · 금감원<br/>[결정 대기 D: Phase 1 포함 여부]<br/>금감원 제재 수집기(크롤러)는 게시판 정찰 뒤 결정<br/>착수 대상 아님(현재)"]
    C1 & C2 & C3 --> R1["collection_attempt 기록<br/>정상 EMPTY와 실패 구분, 재시도 규칙"]
    R1 --> R2["raw_object 저장<br/>raw/{source}/{date}/{key}/{role}__v{n}<br/>SHA-256 같으면 새 버전 안 만듦"]
    R2 --> W2["워터마크 전진<br/>구간 완전성 검증 뒤에만"]
  end
  subgraph S2["2. 문서·상품 등록과 매칭"]
    R2 --> D1["document · product · distributor<br/>document_product"]
    D1 --> M1["코드 매칭 1차 → 이름 정규화 2차<br/>ETF는 KRX 대조 1차, 기준일 뒤 설정분은 PENDING"]
    M1 -->|성공| F1["fund_group<br/>▶ fund_key 발급 (처음 한 번, 고정)"]
    M1 -->|실패 · 모호| F2["match_failure<br/>재시도 / 사람 확인 / 영구 실패"]
  end
  subgraph S3["3. 추출과 절 분할: 원본 파일 → 절"]
    R2 --> E0{"같은 파일 × 같은 파서 버전<br/>EXTRACT_OK 결과가 이미 있음?"}
    E0 -->|예, 건너뜀(EXTRACT_OK만)| E3
    E0 -.->|예: 텍스트·절은 재사용, LLM 6필드 결과는 따로 판단| L1
    E0 -->|아니오 또는 FAILED/PARTIAL 재시도| E1["file_extraction<br/>pdfplumber → canonical text<br/>EXTRACT_OK / PARTIAL / FAILED"]
    E1 --> E2["section<br/>부·절 분할 + 정규 절 분류 칼럼<br/>derived/ 경로에 절 텍스트"]
    E2 --> E3["문서 파싱 상태 집계<br/>PARSE_OK / PARTIAL / FAILED"]
    E2 -.-> L1["llm_field_extraction<br/>LLM 6필드 추출 결과(10월 15일 시작)"]
  end
  subgraph S4["4. 채점: 문서 → CDI 점수"]
    E3 --> P0["pipeline_run 생성<br/>run_kind=SCORE<br/>▶ run_id 발급 지점 ②<br/>▶ upstream_run_id → EXTRACT run 참조"]
    P0 --> P1["채점 대상 선정<br/>score가 대상 칼럼을 직접 가짐(기본값)<br/>[결정 대기 A: 반대면 analysis_target 표 복원]"]
    P1 --> P2["metric_definition 참조<br/>문서 단위 원점수 → score<br/>절은 근거·고칠 곳 위치용<br/>계산 불가는 상태값 + NULL 원점수"]
    P2 --> PS{"파트 A(축 4 고지 충실도) /<br/>파트 B(파일럿 전 축 1·2 읽기 난이도) 분기<br/>두 파트는 합산하지 않음"}
    PS -->|파트 A| PA1["파트 A: 축 4 항목별 판정<br/>금소법 19조 항목별 있음/없음/판정 불가<br/>metric_key = 항목별(예: disclosure_item_07)<br/>+ 옆에 작성기준 항목 점검<br/>(3-1a, 3-1b-① 위치 준수, 간이 3-1)<br/>순서가 다르면 메모만"]
    PS -->|파트 B| PB1["파트 B: 파일럿 전 축 1·2 합산<br/>축별 [0,1] 변환 후 각 1/2(잠정)<br/>metric_key = 파트 B 버전 전용<br/>축 3 포함 버전과 별도"]
    PB1 --> P3["펀드 단위 집계<br/>관측 단위 = 고유 fund_key"]
    P3 --> P4["population_snapshot<br/>층 = 상품군 × 위험등급, 층당 30개 이상<br/>▶ 비교 집단 생성 지점<br/>파트 B 전용"]
    P4 --> P5["층내 백분위 → score<br/>30개 미만 층은 원점수만<br/>파트 B 전용"]
    P5 -.-> P6["펀드 관측치 · 잔차<br/>표 신설 또는 manifest 파일<br/>[결정 대기 C]"]
  end
  subgraph S5["5. 게시와 대시보드"]
    PA1 --> O1["is_official=true 전환<br/>SUCCEEDED인 SCORE run 1개만<br/>▶ 공식 점수 전환 지점"]
    P5 --> O1
    O1 --> OA["파트 A 산출물<br/>항목별 판정 + 감점 표현 후보 위치(절·문자 범위)"]
    O1 --> OB["파트 B 산출물<br/>층내 백분위 + 고칠 곳 위치(절·문자 범위)"]
    OA & OB --> O2["대시보드 읽기 뷰 2개(랭킹·드릴다운)<br/>(검토 번호 B5, 채택)<br/>두 뷰 모두 파트 A·파트 B를 따로 담음"]
    O2 --> O3["대시보드 3화면<br/>랭킹 · 드릴다운 · 근거 절"]
  end
  subgraph S6["6. 평가: 채점 뒤"]
    PA1 -.-> V1A["제재 사례 매핑표<br/>축 4 검증, 대조군 포함"]
    P5 -.-> V1B["사람 · LLM 이해도 조사 원응답<br/>파트 B 검증<br/>CSV + 설정 파일 또는 표<br/>[결정 대기 G]"]
  end
```

### 단계별 표와 실행 종류

| 단계 | 읽는 표 | 만드는 것 | 실행(run) |
|---|---|---|---|
| 실행 시작 | 없음 | `pipeline_run` 1행, EXTRACT run_id | EXTRACT |
| 1 수집 | `source_watermark` | `collection_attempt`, `raw_object`, 원본 파일(`raw/`), 워터마크 전진. 금감원 제재 수집기(크롤러)는 게시판 정찰 결과가 나오기 전까지 착수 대상에서 제외(조건부) | EXTRACT |
| 2 등록·매칭 | `raw_object`, `distributor` | `document`, `product`, `document_product`, `fund_group`(fund_key), `match_failure`. `product_distributor`는 D 결정에 따라 | EXTRACT |
| 3 추출·절 | `raw_object`, `file_extraction`(같은 파일×파서 버전의 EXTRACT_OK 행만 건너뜀. FAILED/PARTIAL은 다시 추출해 덮어씀) | `file_extraction`, `section`(정규 절 분류 포함), 파싱 상태, `derived/` 텍스트, `llm_field_extraction`(LLM 6필드 추출 결과) | EXTRACT. 키는 파일 × 파서 버전(수정 2) |
| 4 채점 | `section`, `fund_group`, `metric_definition`, upstream EXTRACT run | `pipeline_run`(SCORE), `score`(파트 A 항목별 판정·작성기준 항목 점검 + 파트 B 합산 원점수·상태·백분위, metric_key로 구분. 파트 B는 버전별 metric_key), `population_snapshot`(파트 B 전용). A 결정이 반대면 `analysis_target` 표, C 결정이 반대면 펀드 관측치 표 | SCORE. `upstream_run_id`로 EXTRACT 참조, 산식만 바뀌면 3단계 재실행 없음 |
| 5 게시 | `score`, `population_snapshot`, `section` | `is_official` 전환, 파트 A(항목별 판정 + 감점 표현 위치)·파트 B(층내 백분위 + 고칠 곳 위치) 두 산출물, 읽기 뷰 2개 | SCORE |
| 6 평가 | `score`, `section` | 제재 사례 매핑표(축 4 검증, 대조군 포함), G 결정에 따라 사람·LLM 이해도 조사(파트 B 검증) CSV+설정 파일 또는 표 | SCORE run 참조 |

### 결정 대기가 그림에 미치는 범위

| 결정 | 그림 위치 | 결정 뒤 바꿀 것 |
|---|---|---|
| A analysis_target 병합 | 4단계 P1 | 상자 이름만. 흐름 동일. DBML은 병합을 기본값으로 반영 |
| C 펀드 관측치 표 | 4단계 P6 | 점선을 실선으로 바꾸고 「표」 또는 「manifest 파일」 하나만 남김 |
| D product_distributor 시점 | 1단계 C4 | Week 5 포함이면 실선 + 2단계에 `product_distributor` 추가. Phase 2면 상자 제거 |
| G 평가 저장 방식 | 6단계 V1B | 하나만 남김. 채점 이전 단계 영향 없음. V1A(제재 사례 매핑표)는 이 결정과 무관 |
| 제재공시 게시판 정찰 결과 (담당 데이터 엔지니어링·인프라(주영), 기한 2026-10-04. 9차 미팅) | 1단계 C4 | 착수 판단이면 점선을 실선으로 바꿈. 미착수면 상자 제거 |
| B·E·F·H·I | 없음 | 칼럼·제약 설계. 그림 변경 없음 |

### 이 초안이 전제한 것

- ERD v2.2 수정 1~9 중 그림에 들어간 것: 2(추출 키 = 파일 × 파서 버전), 4(정규 절 분류 칼럼), 5(워터마크 표·LLM 추출 표)
- 채점·평가 표 4개 연기(수정 1)에 따라 `score_dependency`·`evaluation_*`·`analysis_target_member`는 그림에 없음
- DB 제품·원문 저장소·Airflow 환경은 2026-10-07 결정. 그림은 논리 흐름만이며 어느 상자가 어느 서버에서 도는지는 정하지 않음
- 소스 간 중복률 측정(「먼저 측정할 것」)은 3단계 절 출력끼리 비교하는 별도 작업이라 그림에 넣지 않음. 중복이 실재하면 2단계와 3단계 사이에 중복 제거 상자가 추가됨
- 3단계 `derived/` 경로는 수정 2에 따라 파일 × 파서 버전 기준(`derived/{raw_sha256}/{parser_version}/…`)이다. 규칙: [원본 보관과 수집·파싱 실패 처리 규칙](storage-and-failure-rules.md) 「파일 경로」
- 두 파트 출력은 09-29 팀 논의 결론, 9차 미팅(09-30) 확정. 제재문 역할(축 4 검증 자료인지 기준인지)은 확인대기: 분석·리서치(민석), 2026-10-04
- Phase 1 대상 상품군은 펀드·ETF(펀드 1순위, ETF 2순위). ELS·예금성·대출성·보장성 제외(9차 미팅). ELS는 Phase 2 검토
- 5단계 O2 「대시보드 읽기 뷰 2개(검토 번호 B5)」는 랭킹·드릴다운 화면 대응이며, 두 뷰 모두 파트 A 항목별 판정과 파트 B 백분위를 따로 담음. 뷰를 파트별로 나눌지는 응답 envelope 결정(10-14)과 함께 정함

## 1단계에서 넘어온 결정 대기 항목

| 항목 | 넘긴 이유 | 근거 위치 |
|---|---|---|
| 소스 간 중복 제거 규칙 | 실제 중복률 모름. 측정 전 규칙 설계는 불필요한 작업 | 「먼저 측정할 것: 소스 간 중복률」 |
| CAS(`blobs/{sha256}`) 채택 재판단 | 원본 보관 규칙이 「소스 간 중복이라는 다른 근거가 생길 때」로 조건을 걸어 둠. 위 측정이 그 조건. 단 CAS는 서로 다른 파일 안의 같은 구간을 못 잡음(불채택 근거) | [원본 보관과 수집·파싱 실패 처리 규칙](storage-and-failure-rules.md) 「미결」 |
| KRX 일별 스냅숏과 상장폐지 후보 | 과거 백필과 이후 증분 수집을 함께 설계. 스냅숏 차집합은 후보 신호. 휴장·실패·불완전 응답을 제외하고 공식 근거와 대조해야 상장폐지 확정 | [점수 저장과 비교 모집단](scoring-and-population.md) 「판매 중 확인」 |
| SCD2 · `is_current` 물리화, 버전 PK와 논리 product_id 분리 | 현재 PK(valid_from/valid_to 두 칸)로 여러 버전 적재 불가 | [점수 저장과 비교 모집단](scoring-and-population.md) 「이력 요구」 |
| 재처리 오케스트레이션(Airflow), 재처리 스케줄·큐 구현 | 실패 처리 규칙이 2단계 책임으로 명시 | [원본 보관과 수집·파싱 실패 처리 규칙](storage-and-failure-rules.md) 「문서 파싱 상태」 |
| 저장 제품·원자적 게시 방식·백업 스케줄 | 원본 보관 규칙이 2단계로 명시 | [원본 보관과 수집·파싱 실패 처리 규칙](storage-and-failure-rules.md) 「미결」 |
| 조건부 검증 규칙의 구현 방식 | 기본값 = DB 중립 적재 검증기, DB 제약은 보강. DuckDB·SQLite·BigQuery는 트리거·FK 강제가 없거나 제한적. CSP는 AWS 사용 확정, GCP 병행 검토 중(9차 미팅) | [데이터 테이블·ERD 설계](data-model.md) 「절과 점수 대상」 |
| enum 구현(PG enum vs CHECK) | DB 제품별 구현 차이 | [스키마 명세](schema-catalog.md) 「Enum 상태값」 |
| PK 물리 타입·발급 방식, CHECK, timestamp 시간대(UTC 명시), decimal 정밀도 | DB 제품 선택 전 | [데이터 테이블·ERD 설계](data-model.md) 「미결」 |
| 공식 run 게시/해제 감사 로그 | `published_at`은 마지막 게시 시각만 보존 | [스키마 명세](schema-catalog.md) 「pipeline_run」 |
| 대규모 별칭 이력 관리 | fund_group 이름 변경 대응을 manifest 밖으로 확장할지 | [데이터 테이블·ERD 설계](data-model.md) 「상품과 법인」 |
| 평가 자료 접근 분리 (검토 번호 B4) | 사람 실험 원응답이 공개 원본과 같은 RAW_ROOT·DB | 같은 위치 |
| 대시보드 서빙 API 계약·승인 점수 뷰 (검토 번호 B5) | 권고: 2단계 첫 항목. 드릴다운·랭킹 쿼리 2개를 먼저 짜 보고 read model 필요 여부 확인 | 같은 위치 |
| artifact 레지스트리 표 (검토 번호 B3) | 경로+sha 7쌍 산재 | 같은 위치 |
| 물리 적재 | DBML은 논리 타입·관계만. DB 결정은 10-07 | [데이터 테이블·ERD 설계](data-model.md) 「미결」 |

## 먼저 측정할 것: 소스 간 중복률

- 2단계의 여러 항목(중복 제거 규칙, CAS 재판단)이 이 측정 하나에 걸림
- 회귀 전에 닫아야 하는 이유: 중복이 실재하면 회귀 관측치와 층화 분모가 실제보다 크게 나오고 표준오차 과소추정. 3단계에서 「회귀를 돌리다 보니 확인」하는 순서면 늦음 → 선행 조건

### 파일 해시로는 0만 나오는 이유 (09-20 변경)

- 간이투자설명서가 DART에서는 별도 문서가 아니라 투자설명서 PDF 안의 절(「요약 정보 <간이투자설명서> 작성기준일…」)
- 금투협은 별도 PDF로 제공, DART는 본문 안에 포함
- 서로 다른 파일 안의 같은 구간이라 파일 해시가 겹칠 수 없음 → 파일 단위 `sha256` 교집합은 구조상 0
- 근거: [DART 본문 PDF 부·절 분할 실현성 검증](records/phase1-erd/dart-section-split.md) 「함의」

### 측정 방법

- 금투협 간이투자설명서 PDF ↔ DART 투자설명서 PDF 내 요약 구간을 절 단위로 대조
- `research/scripts/dart_sections.py`의 절 출력끼리 비교([스크립트](../research/scripts/dart_sections.py))
- 간이투자설명서가 양쪽에서 오는 것만 확인됨. 같은 원고라도 생성 경로가 다르면 해시가 다를 수 있어 실제 중복률 미확인

### 결과별 분기

| 결과 | 다음 작업 |
|---|---|
| 중복 실재 | 소스 간 중복 제거 규칙 설계. CAS는 이 중복을 못 잡으므로 CAS 불채택 근거로 사용 |
| 중복 0 | 중복 제거 규칙·CAS 둘 다 불필요. 「문서 1건 = 펀드 1건」 논증 유지 |

## 수집 일정에 관한 실측

### 금투협 조회 창 (09-20, 호출 7회)

| 요청 기간 | 결과 |
|---|---|
| 1개월 `20260815~20260915` | 6,845행 (5.7MB) |
| 6개월 `20260315~20260915` | 125,069행 (104MB) |
| 11개월 `20251015~20260915` | 225,177행 (186MB) |
| 정확히 1년 `20250915~20260915` | 0행 (657바이트) |
| 1년+1일 / 1년+1개월 | 0행 |
| 2년 전 3일치 `20240813~20240815` | 2,044행 |

- 제약은 한 번에 조회하는 기간 폭. 소급 한계 아님
- 경계: 1년 미만. 정확히 1년부터 0행
- 백필은 언제든 가능. 1년 미만 창으로 분할 → 일정 리스크 아님
- 주의: 창 초과 시 오류가 아니라 HTTP 200 + 정상 XML + 0행. `uRptAllYN` 사례와 같은 형태
  - 넓은 창으로 도는 백필은 「그 기간엔 공시가 없었다」로 오류 없이 잘못 읽음
  - 조치: 수집 모듈에 창 폭 검증 필요
- 응답 크기: 6개월 104MB, 11개월 186MB → 1개월 단위 분할이 현실적
- 조회 창 상세: [데이터 소스 수집 명세](data-sources.md)

### KRX 소급 범위 (09-20)

- KRX가 과거 일자를 최소 10년까지 반환(2016-09-02 기준 226건 조회 성공)
- 「오늘 안 받으면 재구성 불가」는 ETF에 해당하지 않음
- 적재 주기·보관 범위 결정은 2단계에 그대로 둠
- 성격 변경: 「늦으면 잃는다」가 아니라 「매번 다시 받는 비용」 문제
- 상장폐지 후보 차집합도 과거 구간에서 생성 가능. 확정에는 거래일·응답 완전성·공식 상장폐지 근거 필요

### 금감원 제재 API (09-21~22)

- 개인용 키: 한 호출 최대 1개월. 초과 시 `resultCode=030`. 스크립트는 `CHUNK_DAYS=28`
- 일일 조회 건수 30회(`resultCode=033`). 제재·경영유의사항 두 엔드포인트가 같은 키의 한도 공유
- 법인 키 상한은 미확인
- 페이징 없음. 5,700여 건 백필은 기간 분할로만 가능
- 상세: [데이터 소스 수집 명세](data-sources.md)

## KRX 대조 실행 시점

- 두 소스의 기준일이 다르면 신규 설정분이 항상 오탐으로 잡힘
  - 실측: KRX 기준일 09-04, 포털 09-19. 기준일 이후 설정 4건(0.9%)
- 규칙: 포털 `setpDt`가 KRX `basDd`보다 뒤인 건은 오탐이 아니라 `PENDING`
- 2단계의 「KRX 대조를 언제 돌릴 것인가」에 이 규칙 포함
- 근거: [금투협 중복 행과 ETF 이름 규칙 검증](records/phase1-erd/kofia-rows-and-etf-rule.md) 「검증 2: ETF 이름 규칙」

## 검토 의견(승인 아님)

- 출처: 09-23 v2 6관점 검토의 관점별 요약([ERD 설계 변천과 검토 기록](records/phase1-erd/design-review-history.md) 「v2 6관점 검토」)
- 행 수·용량·작업량 추정치의 정확성은 검증하지 않음

### platform 관점: 09-26 인계 골든패스

- 골든패스: 수집→파싱→매칭 12표 + 로더 계약 6단계 + 검증기 6개
  - 검증기 6개: 경로 정규화, EXTRACT_OK 조건부 필수, char 범위, 원본 불변, 시도·바이트 분리, 완료 시 input_manifest
- 채점 5표: 「칼럼 확정, 조건부 규칙은 2단계 백로그」
- DBML 밖 규칙 약 42개(추정): 단일 행 CHECK 14, 교차 행 트리거/검증기 16, 파일 내용 검증 10
  - 2~3명 파트타임 기준 3~5 인·주(추정)를 채점 행 1건 적재 전에 선행
  - 수집→파싱만이면 규칙 6개
- 표 배치 권고: 지금 17, 3단계 예약 3(DBML 제외), 삭제 0

### cloud 관점: 최소 구성

| 항목 | 값 |
|---|---|
| run당 행 수 (추정, ERD v2.1 기준 산정) | score 약 3.6M, score_dependency 약 3.4M(AXIS 이상만 저장하면 0.1M), analysis_target 약 225k, member 약 250~300k. v2.2는 score_dependency·analysis_target·member 표가 없어 이 세 줄은 해당 없음(analysis_target 병합은 결정 대기 A) |
| 전량 재실행 1회 (추정) | 약 8M행 · 5~10GB |
| DB 판단 | Postgres/DuckDB에서 가벼움. SQLite는 단일 writer라 Airflow 병렬 적재에 비권고 |
| 원본 저장 | 금투협 수시공시 백필이 지배. 연 약 250GB (추정, 미측정). 비용은 결정 요인 아님(9차 미팅 이전 판단). AWS 사용 확정, GCP 병행 검토 중(9차 미팅). 비용 지원 없음 → 비용 추정 재검토 필요 |

- 최소 아키텍처 제안: PostgreSQL 1개(core/eval 스키마) + 객체 스토리지
  - 객체 스토리지 구성: raw/ Object Lock, derived/ lifecycle, manifests/ 내용 주소화, restricted/eval/
  - 부가 구성: artifact 표, 게시 규약(임시 키 → sha 검증 → 최종 키 → DB 커밋), 야간 fsck, run 보존 정책

### backend 관점: 드릴다운 쿼리 부담

- 드릴다운(문서→절별 원점수·백분위·근거): 조인 5 + 복합키 3
  - 근거 스팬까지 렌더링하면 실질 조인 7 + JSON 파싱 2단 + structure_manifest 파일 I/O가 요청 경로에 포함
- 층내 최하위 Top-N: 조인 6, 층 조합마다 전수 스캔·정렬 → read model 없이는 문서 총량에 선형
- 응답 envelope 제안: [3단계 입출력 Schema 설계 입력](io-schema.md) 「CDI 출력 요구」

## 실행 환경 요구

| 요구 | 이유 |
|---|---|
| pdfplumber(Python 패키지) | DART 본문 PDF 텍스트 추출과 부·절 분할(PR #51). signal-pipeline 패키지 의존성으로 설치되며 poppler(`pdftotext`) 같은 시스템 패키지는 필요 없음 |
| curl | 금투협 전자공시 호출. Python `urllib`로는 응답이 중간에 잘림(1,499행 중 43행만 도착). 응답이 `</root>`로 끝나는지 확인 필수([금투협 중복 행 검증](records/phase1-erd/kofia-rows-and-etf-rule.md) 「검증 1: 금투협 중복 행」) |
| 금감원 법인 키 요청 IP 등록 | 법인 키에만 요청 IP 등록이 붙음. 수집 서버 IP 확정 전 신청하면 재신청 필요 |

## 별도 작업

- KRX 매칭 실패 229건: 10월 6일 1,167종목 재감사 결과 확인 98건, 이름 후보만 124건, 보류 7건(전체 1,167종목 기준 확인 223·이름 후보만 932·보류 12)([상품·법인 매칭 규칙](matching-rules.md) 「KRX 매칭 실패 처리」). 담당 PM(대현)
  - 2단계 설계 산출물 아님. 칸(`etf_confidence`)이 이미 있어 나중에 채워도 됨

## 미결

| 질문 | 결정 주체 | 필요 시점 |
|---|---|---|
| 소스 간 중복률 측정 담당·일정 | [담당 미정] | 2026-09-30 |
| KRX 매칭 실패 처리 초안(10월 4일 PM, [매칭 규칙](matching-rules.md) 「KRX 매칭 실패 처리」)의 팀 확인 | 팀 | 2026-10-07 |
| KRX 일별 스냅숏 적재 주기. 보관 범위는 10월 4일 PM 초안([원본 보관 규칙](storage-and-failure-rules.md) 「KRX 데이터 보관」) | 데이터 엔지니어링·인프라(주영) | 2026-10-08 |
| 조건부 검증 규칙 구현 방식(적재 검증기 기본안 확정 여부)과 규칙 약 42개의 구현 순서 | 팀 | 2026-09-30 |
| DB 제품·원문 저장소·Airflow 환경 | 팀 | 2026-10-07 |
| 검토 번호 B3·B4·B5 결정 | 팀(09-30 9차 미팅) | 2026-09-30 |

## 참고

- 스키마: [데이터 테이블·ERD 설계](data-model.md)
- 원본 경로·실패 규칙: [원본 보관과 수집·파싱 실패 처리 규칙](storage-and-failure-rules.md)
- 수집 호출 방법: [데이터 소스 수집 명세](data-sources.md)
- 대체된 옛 판단(금투협 「1년 지나면 영구 소실」, KRX 「오늘 안 받으면 재구성 불가」): [조인 키 확인 기록](records/phase1-erd/join-key-checks.md) 「정정 이력」, [ERD 설계 변천과 검토 기록](records/phase1-erd/design-review-history.md)
