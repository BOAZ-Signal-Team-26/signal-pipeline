# 3단계 입출력 Schema 설계 입력

3단계 입출력 Schema 설계(기한 2026-10-14)가 확정할 입출력 Schema(프로그램끼리 주고받는 데이터 약속) 2종의 요구와 검증 설계 재검토 입력.

## 상태

| 항목 | 값 |
|---|---|
| 설계 본문 | 미작성. 이 문서는 입력 목록 |
| 기한 | 2026-10-14 |
| 선행 산출물 | CDI 4축 변수표(09-23), 데이터 처리 요구 명세(09-30) |
| 1단계와의 경계 | 09-16 데이터베이스 Schema는 두 계약을 담을 자리만 두고 모양을 미리 확정하지 않음. v2에서 먼저 들어간 모양은 「스키마에 먼저 들어간 모양」 |
| LLM 추출 JSON 공통 계약 | 10월 24일 초안, 10월 30일 PM(대현) 리뷰 반영(아래 「LLM 추출 결과 JSON 공통 계약」). 추출 필드는 11월 4일 확정(아래 「추출 필드 목록」). 필드별 `value` 구조는 11월 14일 확정(아래 「필드별 `value` 구조」) |

## 확정할 데이터 계약 2종

| 계약 | 생산 | 소비 |
|---|---|---|
| LLM 추출 결과 JSON | 구조화 층(텍스트에서 필드 추출, LLM) | 적재 층, 고지 충실도 판정 |
| CDI 출력(파트 A 고지 점검 + 파트 B 읽기 난이도) | 채점 | 대시보드·API(드릴다운 포함) |

## LLM 추출 결과 JSON 요구

| 소스/필드 | 실제 형태 | 논리 타입·처리 | 목적지 |
|---|---|---|---|
| LLM 추출 필드 4개 | 11월 4일 확정(「추출 필드 목록」) | 문자열·숫자·목록과 값 상태, 근거 구간 | 3단계 계약. score_payload로 대체하지 않음 |
| CDI 지표 | 절/문서/문서쌍 혼재 | 계산 단위·분모·원값·결측 사유를 함께 정의 | metric_key별 score(v2). 지표 계약은 CDI 산식 담당 |

- 초안 6필드(유형·판매사·위험등급·수수료·원금손실·핵심 위험)는 11월 4일 AI 추출 4개, 규칙 추출 2개, 제외로 정리됨(「추출 필드 목록」)
- 예약 필드(6필드 밖): `risk_grade_basis`(위험등급 산정 기준. 주간 수익률 변동성, VaR 등 산정 방식 이름), `risk_grade_measure`(그 기준의 측정값). 원본 추출값으로 받음. 예약, 추출 미실시. 10월 21일 100건 비용 실측 뒤 추출 여부 결정(PM(대현) 10월 8일). 저장은 llm_field_extraction의 field_name 값이라 표 구조 변경 없음([데이터 테이블·ERD 설계](data-model.md) 「product / fund_group」 risk_grade)
- 필드별 요구
  - 값 상태: 값 있음 / 미발견 / 추출 실패 구분
  - 근거 구간: section 또는 파일 + char 범위
- 결측 규칙
  - 원금손실 고지 미발견: 추출 성공 후 미발견과 추출 자체 실패 구분. 후자를 「고지 없음」으로 계산 금지
  - 수수료 등 중첩 구조·자유 텍스트·목록: 임의 단일 문자열·실수로 평탄화 금지. 값·단위·적용 클래스·근거 section/offset 정의 필요
  - 금액·비율: 단위 없이 숫자만 넘기지 않음
- LLM 추출 필드 출력은 점수 출력과 별도 계약
- 입력 기록(10월 9일): 시도마다 `request.json`에 보낸 문서 텍스트, `input_sha256`, `inputs`(원본 파일·파서 버전·절 또는 문자 범위)를 남기고 `llm_field_extraction.input_sha256`에 같은 해시를 적음. 해시 규칙과 재호출 생략 조건은 [원본 보관 규칙](storage-and-failure-rules.md) 「LLM 호출 저장」

## 추출 필드 목록

- 상태: 11월 3일 분석·리서치(민석)·데이터 사이언스(다빈) 정리, 11월 4일 확정(중복 제거 방식은 PM(대현)·데이터 엔지니어링·인프라(주영) 답변으로 확정). 필드 4개와 뽑는 내용은 확정이고, 환매 조건의 `field_name`(지금은 제안 이름 `redemption_terms`)만 미결(아래 「미결」). 추출 모듈은 이름이 확정되기 전에 적재하지 않음
- 근거: Notion 「투자설명서에서 추출할 6개 필드 확정」 티켓과 하위 페이지 「투자설명서에서 추출할 6개 필드 확정 - 2026/11/3」
- 고른 기준
  1. 법에 근거가 있음. 금소법 19조 1항 1호 나목 항목이며 점검표 v0의 판정 대상과 같음([점수 저장과 비교 모집단](scoring-and-population.md) 「점검표 v0 판정 대상」)
  2. 상품끼리 나란히 놓고 비교할 수 있음

### AI로 뽑는 값 4개

| 이름 | `field_name` | 뽑는 내용 | `value` | 출처 절 | 점검표 | 3개로 줄일 때 |
|---|---|---|---|---|---|---|
| 수수료와 보수 | `fee_structure` | 클래스별 선취판매수수료, 후취판매수수료, 총보수, 동종유형 총보수 | 목록. 클래스마다 클래스명 문자열, 수수료 숫자 4개, 선취·후취 판매수수료 각각의 부과 기준·적용 조건 문자열 | 제2부 13절, 요약정보 | 4.1 | 유지 |
| 원금손실 고지 | `principal_loss_notice` | 원금손실 가능성이나 원본 비보장을 말하는 대표 문장 1개 | 문자열 | 표지, 제2부 10절 | 나2 | 유지 |
| 핵심 위험 문구 | `key_risk_phrases` | 손실 원인을 설명한 위험 문장. 항목마다 한 문장 | 문자열 목록, 최대 5개 | 제2부 10절 | 나2 | 유지 |
| 환매 조건 | `redemption_terms`(제안 이름) | 보유기간 구간별 환매수수료 | 목록. 구간마다 기간 문자열, 부과 기준 문자열, 비율 숫자 | 제2부 11절 나목 | 4.2 | 뺌 |

- 일정이 밀리면 환매 조건을 먼저 뺌. 비용 상한을 넘을 때 줄이는 순서(모델 → 문서 수 → 항목 수)의 마지막 단계

### AI로 뽑지 않는 값

| 이름 | 방법 | 이유 |
|---|---|---|
| 위험등급 `risk_grade` | 표지에서 코드 규칙으로 뽑음(PR #41) | 표지의 같은 자리에 늘 있음(10월 7일 10차 미팅) |
| 상품 유형 `product_type` | 수집 데이터에서 가져옴. 자산군이 필요하면 펀드명 끝 유형 표기를 규칙으로 읽음 | 펀드·ETF 구분은 수집 단계에 있음 |
| 판매사 | 뽑지 않음 | 점검표 판정 항목이 아님. 판매회사 명단 기재 여부가 문서마다 다름 |
| 투자목적과 전략 | 뽑지 않음 | 10월 14일 11차 미팅 결정. 점검표 나1은 절 규칙으로 판정 |

### 필드 규칙

1. 원금손실 고지와 핵심 위험 문구의 경계
   1. 원금손실 가능성이나 원본 비보장을 말하는 문장은 원금손실 고지 쪽 문장. 그중 대표 1개만 넣음
   2. 대표 문장은 표지 문장을 우선함. 표지에 없으면 제2부 10절에서 원금손실이나 원본 비보장을 말하는 첫 문장. 10절 첫 문장이 「모투자신탁 위험을 포함했다」 같은 안내 문장인 문서가 있음
   3. 핵심 위험 문구는 시장위험, 환율위험, 신용위험, 유동성위험처럼 손실 원인을 설명하는 문장만. 항목마다 한 문장
2. 중복 제거
   1. 프롬프트에서 핵심 위험 문구에 원금손실 문장을 넣지 말라고 지시함
   2. 필드별 변환이 끝난 뒤 문서 단위로 한 번 도는 후처리에서, 두 필드의 근거 위치가 한 글자라도 겹치면 원금손실 고지에만 남기고 핵심 위험 문구에서 지움(「변환·검증 순서」 6). 이 계약은 필드를 하나씩 따로 처리하므로 필드 단위 변환에서는 겹침을 볼 수 없음
3. 숫자 단위: 보수는 연 %. 판매수수료와 환매수수료는 원문의 부과 기준(납입금액 / 환매금액 / 이익금 등)과 적용 조건(「3년 미만 환매 시」 같은 기간)을 문자열로 함께 저장함. 후취판매수수료는 환매금액 기준이거나 일정 기간 안에 환매할 때만 붙는 상품이 있으므로 기준을 납입금액으로 가정하지 않음. 같은 70이라도 기준에 따라 뜻이 다름
4. 환매수수료가 없는 펀드는 빈 목록과 근거 문장. ETF는 환매 대신 상장 매매를 하므로 환매 조건을 추출하지 않음(아래 「필드별 `value` 구조」의 `redemption_terms` ETF 항목)

### 필드별 `value` 구조

- 상태: 11월 6일 PM(대현) 결정, 11월 14일 데이터 엔지니어링·인프라(주영) 검토 완료([이슈 #76](https://github.com/BOAZ-Signal-Team-26/signal-pipeline/issues/76)). 아래 「LLM 추출 결과 JSON 공통 계약」의 envelope 안 `value` 칸의 구조만 정함
- 공통
  - 숫자는 공통 규칙대로 `{"amount": 1.0, "unit": "%"}`. 원문이 「없음」이면 `{"amount": 0, "unit": "%"}`, 원문에 칸이 없거나 「-」이면 그 키를 `null`
  - 수수료 칸마다 원문 셀 그대로를 `text`에 둠(「납입금액의 1.00% 이내」). 「이내」 같은 상한 표현은 `text`로만 남기고 숫자는 적힌 값 그대로
  - 키 이름은 영어 snake_case. 원문 문자열은 정규화하지 않음

#### `principal_loss_notice`

- `value`: 문자열. 대표 문장 1개(필드 규칙 1-2). `raw_text`와 같은 값
- `evidence`: 1개(그 문장 위치)
- 문서에 원금손실 고지가 없으면 `NOT_FOUND`(`NOT_IN_DOCUMENT`)

#### `key_risk_phrases`

- `value`: 문자열 배열, 원소 1~5개. 원소마다 한 문장
- `evidence`: `value`와 같은 길이. `value[i]`의 근거는 `evidence[i]`. 조회용 근거 칼럼 3개는 `evidence[0]`
- 중복 제거(필드 규칙 2)로 원소를 지우면 같은 순서의 `evidence`도 지움. 남은 원소가 있으면 `FOUND` 그대로이고 조회용 근거 칼럼을 새 `evidence[0]`으로 다시 채움
- 근거를 못 찾은 원소는 그 원소만 지우고(`value[i]`와 `evidence[i]`) 남은 원소가 있으면 `FOUND`, `notes`에 「근거 없는 문장 n개 삭제」. 모두 못 찾으면 FAILED(`EVIDENCE_NOT_LOCATED`)(11월 7일 PM 결정)
- 원소가 모두 지워지면 `NOT_FOUND`(`NOT_IN_DOCUMENT`). `value` null, `evidence` 빈 배열, `checked_section_ids`는 이번 입력의 출처 절, `notes`에 「중복 제거로 n개 삭제」. 공통 계약상 `FOUND`는 `evidence` 1개 이상이어야 해서 「FOUND 빈 목록」은 쓸 수 없음. 「NOT_FOUND 허용 조건」을 만족하지 않으면 그 규칙대로 `UNDETERMINED`(`SOURCE_SECTION_MISSING`)
  - 단 앞에서 근거를 못 찾아 지운 원소(「근거 없는 문장」)가 있었으면 문서에 없다고 할 수 없으므로 FAILED(`EVIDENCE_NOT_LOCATED`)(11월 7일 CodeRabbit 검토 반영). 이때는 공통 계약대로 `value` null, `evidence`·`checked_section_ids` 빈 배열(`checked_section_ids`는 NOT_FOUND일 때만 채움)
- 점검표 나2는 이 필드가 `NOT_FOUND`이면 「없음」(점수 저장과 비교 모집단 「점검표 v0 판정 대상」)

#### `fee_structure`

```json
{
  "classes": [
    {
      "class_name": "수수료선취-오프라인(A1)",
      "front_load": {"rate": {"amount": 1.0, "unit": "%"}, "basis": "납입금액", "condition": null, "text": "납입금액의 1.00% 이내"},
      "back_load": {"rate": {"amount": 0, "unit": "%"}, "basis": null, "condition": null, "text": "없음"},
      "total_fee": {"amount": 0.845, "unit": "%"},
      "peer_total_fee": {"amount": 0.97, "unit": "%"}
    }
  ]
}
```

- `classes`: 1개 이상. 원문 표의 클래스 순서대로. 클래스가 없는 펀드는 원소 1개에 `class_name` null
- `front_load`·`back_load`(선취·후취 판매수수료): `rate`, `basis`(부과 기준, 원문 표현: 「납입금액」「환매금액」 등), `condition`(적용 조건, 원문 표현: 「3년 미만 환매시」 등. 없으면 null), `text`(원문 셀)
- `total_fee`·`peer_total_fee`(총보수·동종유형 총보수): 연 %. 원문에 없으면 null
- `evidence`: 수수료 표 정리본이 입력에 붙었는지에 따라 다름(11월 28일 PM 결정, [이슈 #99](https://github.com/BOAZ-Signal-Team-26/signal-pipeline/issues/99))
  - 정리본이 붙은 입력: 프롬프트는 클래스마다 1개, `classes`와 같은 순서로 요구함. i번째 근거는 i번째 클래스 이름이 제2부 13절 원문 표에 적힌 셀. 위치를 찾은 근거만 남기고, 1개 이상 찾으면 `FOUND`. 근거가 확인되지 않은 클래스가 있으면 `notes`에 「클래스별 근거 확인 n/m(위치를 못 찾은 근거 k개, 남은 근거의 원래 순번 …)」. 근거를 `classes` 순서로 요구하므로 원래 순번이 클래스 순번. 하나도 못 찾으면 FAILED(`EVIDENCE_NOT_LOCATED`). 근거 수가 클래스 수보다 적거나 일부를 못 찾았다고 실패로 두지 않는 근거: 11월 28일 전체 실행(504건)에서 실패로 두면 수수료 실패가 20건에서 128건으로 늘었고 그중 126건이 그 전에 FOUND였음(11월 28일 PM 결정)
  - 정리본이 없는 입력(표를 읽지 못한 문서): 1개 이상. 첫 항목은 수수료 표의 첫 클래스 행. 첫 클래스 밖의 값은 근거로 확인되지 않은 값으로 읽음. 클래스별로 요구하지 않는 근거: 2026-11-07 실측에서 근거 1개 위치 확정도 8%가 실패함(PDF 표 텍스트가 셀을 섞음)
- 수수료 표 정리본(`fee-table-v1`): 파서(`parsing/fee_table.py`)가 제2부 13절 쪽의 PDF 표를 클래스별 행으로 정리해 `derived/{raw_sha256}/fee-table-v1/fee_tables.json`에 둠. 상태가 OK이고 입력에 제2부 13절이 있으면 `fee_structure` 입력 끝에 「클래스 이름: 열 이름=값; …」 줄로 붙임(`extraction/fee_input.py`). 셀 텍스트는 잘리거나 공백이 사라질 수 있어 근거 위치는 계속 원문 절에서 찾음
- 표 값 보정: 정리본이 붙은 입력은 변환 단계에서 `total_fee`를 정리본의 「총보수」 열 값으로, `peer_total_fee`를 「동종유형」이 들어간 열 값으로 바꿈. 셀이 「-」이면 두 값 모두 null. 빈 칸은 총보수는 모델 값 유지(병합 셀이라 값이 첫 행에만 있는 경우), 동종유형은 null(비교 유형이 없는 클래스라 비어 있는 경우가 대부분). 모델이 「총보수·비용」(기타비용 포함)을 총보수로 고르는 열 오류를 막기 위함(11월 28일 PM 결정). 클래스는 공백을 지운 이름이 정확히 같은 행 하나, 없으면 짧은 쪽이 긴 이름 안의 클래스 코드(「(A)」 또는 맨 앞 「A(…)」)인 행 하나와 맞춤. 이름으로 못 맞춘 클래스는 행 수가 같고 이름으로 맞춘 클래스가 모두 같은 순서의 행일 때만 같은 순서의 행과 맞춤. 맞는 행이 없거나 셀이 숫자가 아니면 모델 값 유지. 바꾼 개수는 `notes`에 「표 정리본 값으로 보정: …」. 기간별로 보수가 내려가는 펀드는 첫 표(최초 기간) 값
- 표가 요약정보와 제2부 13절에 함께 있고 값이 다르면 `UNDETERMINED`(`AMBIGUOUS`), 후보는 `notes`

#### 환매 조건 (`redemption_terms`)

```json
{
  "tiers": [
    {"period": "90일 미만", "basis": "이익금", "rate": {"amount": 70, "unit": "%"}, "applies_to": null}
  ]
}
```

- `field_name`: `redemption_terms`(11월 14일 데이터 엔지니어링·인프라(주영) 확정). 지금까지 문서·예시가 쓴 이름이고, 다른 필드와 같은 영어 snake_case
- `tiers`: 보유기간 구간 순서대로. `period`(원문 기간 표현), `basis`(부과 기준 원문 표현), `rate`, `applies_to`(공통 규칙. 전체 클래스면 null)
- 환매수수료가 없는 펀드(필드 규칙 4): `FOUND`, `tiers` 빈 배열, `evidence`는 「환매수수료 없음」을 말하는 문장 1개
- ETF: LLM을 호출하지 않고 이 필드의 추출 행도 만들지 않음(11월 6일 PM 결정)
  - 호출 생략 기준(임시): 보고서명에 「상장지수」가 있으면 ETF로 봄(`extraction/inputs.py` `is_etf`). 상품 매칭 전이라 이름 규칙(`NAME_ONLY` 수준)만 쓸 수 있고, 비용을 줄이려는 기준이지 ETF 확정이 아님. 11월 7일 504건 실행에서 101건을 뺐고, 보고서명으로 확인한 오분류는 0건(KRX 목록과는 대조하지 않음)
  - 제외 기록: `runs/{run_id}/llm/excluded_etf.json`(문서 id, 접수번호, 보고서명, 재간접 여부). DB에는 행이 없으므로, 행이 없는 문서가 ETF라서인지 추출 실패·미실행이라서인지는 이 파일로 구분함
  - 점검표 4.2 판정은 이 파일이나 행 유무가 아니라 상품 유형(`etf_confidence = 'KRX_CONFIRMED'`)으로 「적용 대상 아님」을 정함. 이름 규칙으로 「적용 대상 아님」 행을 만들지 않는 이유: ETF로 확정되지 않은 문서가 4.2에서 면제될 수 있음(11월 15일 PM 결정)
  - 상품 매칭이 생기면 호출 생략 기준도 상품 유형으로 바꿈
- 환매금지형: 모델이 판단해 `NOT_APPLICABLE`(`OUT_OF_SCOPE`)

## LLM 추출 결과 JSON 공통 계약

LLM 추출 필드 전부에 같은 모양으로 적용하는 envelope·상태·결측·근거 규칙. 10월 24일 데이터 엔지니어링·인프라(주영) 초안, 10월 30일 PM(대현) 리뷰 반영.

### 적용 범위

- 공통 계약이 정하는 것: 필드 1건의 JSON envelope, 상태값과 `result_status` 대응, 결측 표기, 값 표기 규칙(원문·단위·목록), 근거 위치 형식, 입력 참조 형식
- 필드 이름·출처 절: 「추출 필드 목록」(11월 4일 확정)
- 필드별 정의가 정하는 것(데이터 엔지니어링·인프라(주영)): `value`의 JSON 구조(목록 원소의 키 이름 등), 표지(HTML) 출처 필드의 근거 표기
- 계약 밖: 문서 작성기준일은 규칙 기반 추출([데이터 처리 요구 명세](processing-requirements.md) 4-4). 부·절 제목 위치는 `structure.json`이 정본. 둘 다 LLM 입력을 고를 때 참조만 함

| 파일·칼럼 | 내용 | 규칙 |
|---|---|---|
| `request.json` | 보낸 문서 텍스트, `input_sha256`, `inputs`, 프롬프트·모델 식별 | 입력 정본([원본 보관 규칙](storage-and-failure-rules.md) 「LLM 호출 저장」) |
| `response.json` | 모델 원응답 바이트 그대로 | 불변. 해시는 `llm_field_extraction.response_sha256` |
| `llm_field_extraction.value_json` | 원응답을 이 계약으로 정규화한 결과 | 아래 envelope. 적재 검증 대상 |
| `evidence_section_id`·`evidence_char_start`·`evidence_char_end` | `value_json.evidence[0]` 복사 | 조회용. 정본은 `value_json` |

### envelope (필드 1건)

| 키 | 타입 | 필수 | 의미 |
|---|---|---|---|
| `contract_version` | int | 필수 | 이 계약의 판. 지금 1 |
| `field_name` | string | 필수 | `llm_field_extraction.field_name`과 같은 값 |
| `status` | string | 필수 | 아래 「상태값」 5개 중 하나 |
| `value` | 필드별 | `status = FOUND`일 때 필수, 그 외 null | 구조는 필드별 정의 |
| `raw_text` | string \| null | `FOUND`일 때 문자열 필수, 그 외 null | 값의 원문. 정규화하지 않음 |
| `reason_code` | string \| null | `FOUND`일 때 null, 그 외 문자열 필수 | 아래 「결측 표기」 |
| `evidence` | 배열 | `FOUND`일 때 1개 이상, 그 외 빈 배열 | 아래 「근거 위치」 |
| `checked_section_ids` | int 배열 | `NOT_FOUND`일 때 1개 이상, 그 외 빈 배열 | 변환기가 확인한 출처 절 목록. 「없음」 판정의 검사 절 기록([데이터 테이블·ERD 설계](data-model.md) 「근거 위치 계약」). 아래 「NOT_FOUND 허용 조건」 |
| `notes` | string \| null | 선택. 없으면 null | 모델이 남긴 설명. 판정에 쓰지 않음 |

### 상태값

| `status` | `result_status` 칼럼 | `value` | `reason_code` | 의미 |
|---|---|---|---|---|
| FOUND | OK | 필수 | null | 문서에서 값을 찾음 |
| NOT_FOUND | OK | null | NOT_IN_DOCUMENT | 추출은 끝났고 문서에 해당 내용이 없음. 「고지 없음」 판정의 입력 |
| UNDETERMINED | UNDETERMINED | null | AMBIGUOUS, SOURCE_SECTION_MISSING | 읽었으나 하나로 정하지 못함, 또는 출처 절이 추출되지 않음 |
| NOT_APPLICABLE | NOT_APPLICABLE | null | OUT_OF_SCOPE | 문서 종류·상품 유형상 이 필드의 대상이 아님 |
| FAILED | FAILED | null | CALL_FAILED, PARSE_FAILED, SCHEMA_INVALID, EVIDENCE_NOT_LOCATED | 호출·파싱·계약 검증·근거 위치 변환 실패. 재호출 대상 |

- `result_status = PENDING`은 계획 행. `value_json`은 NULL
- 「문서에 값이 없음」은 `OK` + `NOT_FOUND`로 둠(10월 25일 PM(대현) 동의, 아래 「NOT_FOUND 허용 조건」과 함께 확정). 채점의 파트 A 「없음 = OK·raw_score 0」([데이터 테이블·ERD 설계](data-model.md) 「두 파트 출력의 저장 계약」)과 같은 방식이고, DDL의 「OK이면 `value_json` 필수」 제약을 만족함. enum 변경 없음
- `result_status`만 보면 NOT_FOUND도 「값 있음」으로 세짐. 값 유무는 `value_json->>'status'`로 보고, 조회용 view를 둠(`value_json`은 jsonb, PR #59 물리 결정 4). 이름·위치는 추출 모듈 구현 때
- 적재 검증은 아래 「변환·검증 순서」 7

### NOT_FOUND 허용 조건

- 모델은 입력에서 빠진 절을 모르므로, 「없음」은 변환기가 확인해서 정함
- 필드별 정의의 출처 절이 모두 다음을 만족할 때만 NOT_FOUND를 남김
  - 절 범위가 있음(`SECTION_BOUNDARY_NOT_FOUND`가 아님)
  - 절 전체가 이번 입력(`request.json`의 `inputs`)에 들어감. 절 일부·문자 범위만 보냈으면 만족하지 않음. 필드별 정의가 절 일부를 출처로 정했으면 그 범위 전체가 들어가야 함
- 하나라도 만족하지 않으면 모델이 NOT_FOUND를 돌려줘도 UNDETERMINED(`SOURCE_SECTION_MISSING`)로 바꿈. FOUND·AMBIGUOUS·NOT_APPLICABLE은 바꾸지 않음(근거가 확인된 값은 출처 절 일부가 빠져도 유효)
- FOUND를 유지할 때 조건을 만족하지 않은 출처 절은 `notes`에 「출처 절 누락: section_id …」로 남김(나중에 추적용)
- `checked_section_ids`는 확인한 출처 절 전체. 위 조건을 통과해야 NOT_FOUND이므로 완전성은 따로 기록하지 않음
- 「추출 실패」(FAILED·UNDETERMINED)를 「문서에 없음」(NOT_FOUND)으로 세지 않음. 채점은 NOT_FOUND만 「고지 없음」으로 봄

### 결측 표기

| `reason_code` | 상태 | 뜻 | 재호출 |
|---|---|---|---|
| NOT_IN_DOCUMENT | NOT_FOUND | 출처 절을 읽었고 해당 내용이 없음 | 안 함 |
| SOURCE_SECTION_MISSING | UNDETERMINED | 출처 절이 `SECTION_BOUNDARY_NOT_FOUND`이거나 입력에 전부 들어가지 않음. 변환기가 정함 | 안 함. 저장된 `response.json`을 이번 입력으로 다시 변환해 정함 |
| AMBIGUOUS | UNDETERMINED | 서로 다른 값이 여러 곳에 있어 하나로 못 정함. 후보는 `notes`에 | 안 함(재호출 생략 키가 같으면 재사용) |
| OUT_OF_SCOPE | NOT_APPLICABLE | 필드 대상 아님(예: 환매금지형 상품에 환매 조건 필드) | 안 함(재호출 생략 키가 같으면 재사용) |
| CALL_FAILED | FAILED | API 오류·시간 초과 | 함 |
| PARSE_FAILED | FAILED | 응답이 JSON이 아님 | 함 |
| SCHEMA_INVALID | FAILED | envelope·필드 구조 검증 실패 | 함 |
| EVIDENCE_NOT_LOCATED | FAILED | `quote`를 절 텍스트에서 찾지 못함 | 변환기 재실행 뒤에도 못 찾으면 함 |

- 재호출 생략 조건은 [원본 보관 규칙](storage-and-failure-rules.md) 「LLM 호출 저장」 그대로: `document_id`·`field_name`·`input_sha256`·`prompt_sha256`·`model_name`·`model_params`가 모두 같고 이전 시도가 `result_status` OK·UNDETERMINED·NOT_APPLICABLE 중 하나이면 재사용, FAILED이면 재호출(11월 6일 PM 결정). 같은 입력·프롬프트·모델이면 같은 답이 나와 재호출은 비용만 들기 때문. 재사용 때는 「재사용한 결과」대로 이번 입력으로 다시 변환하므로 `SOURCE_SECTION_MISSING`은 이번 입력 기준으로 다시 정해짐

### 값 표기 공통 규칙

- `raw_text`: 모델이 값으로 읽은 원문 구간 그대로. 공백·기호 정리 금지
- 숫자: `{"amount": 1.5, "unit": "%"}`. 단위 없는 숫자 금지. 통화 단위는 `KRW`. 원문 표기는 `raw_text`
- 날짜: `YYYY-MM-DD`
- 목록·중첩 구조(수수료 등): 배열·객체 유지. 단일 문자열·실수로 평탄화하지 않음
- 적용 클래스: `applies_to`(클래스 이름 배열, 전체 적용이면 null)
- `value`의 구조 자체는 필드별 정의

### 근거 위치

- `evidence[{"section_id", "char_start", "char_end", "quote"}]`. 여러 구간 허용, 첫 항목이 대표 구간이고 칼럼 3개에 복사
- 범위는 그 절의 파서 버전이 만든 canonical text 기준 Unicode code point 반열린 구간, 절 범위 안([데이터 테이블·ERD 설계](data-model.md) 「적재 검증 규칙」 15)
- 모델은 `quote`(원문 인용)만 돌려주고 절 식별자는 돌려주지 않음. 입력 텍스트에 `section_id`를 넣으면 파서 버전이 바뀔 때 `input_sha256`이 달라져 재호출 생략이 깨짐
- 변환기가 `inputs` 순서대로 각 절 텍스트에서 `quote`를 찾아 `section_id`·`char_start`·`char_end`를 채움. 이번 입력의 절만 찾으므로 입력 밖 절을 가리킬 수 없음
- 저장 위치: `char_start`·`char_end` = 그 절의 `section.char_start` + 절 텍스트 안 위치. 절 안 위치를 그대로 저장하지 않음
- 찾는 방법: 절 텍스트와 `quote` 모두 연속 공백(공백·줄바꿈·탭)을 공백 하나로 줄여 찾고, 찾은 위치를 원래 텍스트 위치로 되돌림. `quote`는 찾은 원래 구간 텍스트로 다시 씀(`quote` = canonical text의 그 구간). 그 밖의 정규화(NFC 등)는 하지 않음
- 여러 곳에서 일치하면 같은 절이든 다른 절이든 `inputs` 순서로 첫 구간을 쓰고 `notes`에 「다중 일치 n회」를 남김. 위치가 중요한 필드는 필드별 정의에서 인용 길이를 정함. 절 경계를 넘는 `quote`는 못 찾음으로 처리
- 그대로 못 찾을 때 쓰는 단계(11월 7일 PM 결정. 10건 실측에서 PDF 줄바꿈이 단어를 끊거나 표 칸 글자·쪽 머리말이 문장 중간에 끼어 원문 인용도 못 찾음). 앞 단계에서 찾으면 멈춤
  1. 공백을 모두 지우고 찾음
  2. 근사 일치: 같은 절에서 유사도 0.9 이상인 구간. 유사도는 공백을 뺀 인용과 공백을 뺀 원문 후보 구간의 Python `difflib.SequenceMatcher(autojunk=False).ratio()`. 후보 구간은 인용의 8자 조각이 원문에 나오는 위치로 시작점 후보를 정해(조각이 많이 맞는 시작점 3개, 각 ±10자), 길이를 인용의 0.8~1.2배로 바꿔 가며 비율이 가장 높은 구간. 같으면 앞 구간. 공백을 뺀 인용이 20자 미만이면 쓰지 않음(「A클래스 1%」처럼 한두 글자가 다른 행을 뜻함). `notes`에 「근사 일치 0.xx」
  3. 끼어든 글자 건너뛰기(`principal_loss_notice`·`key_risk_phrases`만. 수수료는 쓰지 않음): 인용 글자의 0.9 이상이 순서대로 일치하고 구간 길이가 인용의 1.5배 이하. 공백을 뺀 인용이 20자 미만이면 쓰지 않음(2와 같음). `notes`에 「근사 일치 0.xx」. 지어낸 문장은 이 기준을 넘지 못함(실측 0.2~0.4)
  - 2·3은 인용과 원문 구간의 숫자가 값으로 모두 같고, 인용에 없는 다른 클래스 이름이 구간과 구간 바로 앞 12자 안에 없고, 클래스 표시가 인용보다 많지 않을 때만 받음(1.00%와 1.0%는 같음). 같은 표의 다른 클래스 값이나 바뀐 금액을 근거로 받지 않기 위함(11월 7일 Codex 검토 반영). 수수료 표 셀을 어절 근접으로 받는 방식은 다른 클래스 행을 이어 붙이는 오인정이 재현돼 아래 4의 제한을 둠
  - 인용에 든 클래스 이름이 구간에 있는지는 보지 않음. PDF 표 텍스트가 클래스 이름을 잘라 내기 때문(「퇴직연금」이 「퇴」로 나옴). 앞 12자까지 보는 것은 구간이 클래스 이름을 빼고 「클래스…」부터 시작하는 경우를 막기 위함(11월 8일 결정)
  - 부정 표현(않·없·아니·못) 수가 같아야 하는 조건은 문장 필드(`principal_loss_notice`, `key_risk_phrases`)에만 적용(「발생할 수 있습니다」와 「없습니다」는 다름, 11월 7일 CodeRabbit 검토 반영). 수수료처럼 값이 숫자 구조인 필드는 모델이 원문의 「않습니다」를 빠뜨린 인용도 있어 적용하지 않음(11월 8일 결정)
  4. `fee_structure`만: 4어절 이하 인용의 어절이 같은 절 200자 안에 순서대로 있고(숫자는 값으로 비교) 그 구간에 인용에 없는 클래스 이름이나 클래스 표시(「클래스」, 「(A)」 같은 괄호 코드)가 더 들어 있지 않고, 인용 어절 사이에 인용에 없는 다른 수수료·보수 항목 이름(「선취판매수수료」, 「운용보수」 등)이 끼지 않으면 일치. 「후취판매수수료 1% 선취판매수수료 없음」에서 「후취판매수수료 없음」 인용이 두 항목의 셀을 이어 붙여 일치하지 않게 하기 위함(11월 11일 CodeRabbit 검토 반영). `notes`에 「토큰 근접 일치」. PDF 표 텍스트가 셀을 다른 칸과 섞어 끊기 때문(11월 7일 PM 결정)
  - 2~4로 찾으면 `quote`는 원문 구간으로 다시 씀. 문장 필드(`principal_loss_notice`, `key_risk_phrases`)는 `value`와 `raw_text`도 그 원문 구간으로 바꿈(`principal_loss_notice`의 `value` = `raw_text` 규칙 유지)
- 못 찾으면 FAILED(`EVIDENCE_NOT_LOCATED`). 변환기 문제일 수 있으므로 재호출 전에 저장된 `response.json`으로 변환기를 다시 돌리고, 그래도 못 찾을 때만 재호출
- 표지(HTML) 출처 필드의 근거 형식은 필드별 정의에서 정함(「미결」)

### 재사용한 결과

- 재호출 생략 규칙은 파서 버전이 올라도 보낸 텍스트가 같으면 이전 결과를 재사용함([원본 보관 규칙](storage-and-failure-rules.md) 「LLM 호출 저장」). 파서 버전이 바뀌면 `section` 행이 새로 생겨 `section_id`·위치가 달라지므로 이전 근거를 그대로 복사하지 않음
- 재사용 때 이전 `response.json`을 이번 입력으로 다시 변환함(근거 위치와 「NOT_FOUND 허용 조건」을 이번 입력 절로 다시 확인). 변환이 실패하면 재사용하지 않고 재호출
- 재사용 행은 이번 실행의 `run_id`로 새로 만듦
  - `request.json`은 이번 실행에 새로 씀(이번 `inputs`). `reused_from`에 원래 행의 `run_id`·`extraction_id`
  - `response.json`은 쓰지 않음. `raw_response_path`·`response_sha256`은 원래 실행의 것
  - `input_tokens`·`output_tokens`는 NULL(비용 중복 집계 방지)
  - `is_selected`는 일반 행과 같은 규칙((run_id, document_id, field_name)당 최대 1개)
- 재사용 키에 파서 버전을 넣는 안은 쓰지 않음: 같은 텍스트에도 유료 재호출이 생김

### 변환·검증 순서

처음 실패한 단계의 `reason_code`를 씀.

1. 호출: API 오류·시간 초과 → CALL_FAILED
2. 응답 파싱 → PARSE_FAILED
3. envelope·필드 구조 검증 → SCHEMA_INVALID
4. 근거 위치 찾기(FOUND) → EVIDENCE_NOT_LOCATED
5. 출처 절 확인(NOT_FOUND) → UNDETERMINED(SOURCE_SECTION_MISSING)
6. 문서 단위 후처리(중복 제거): 문서의 모든 필드 변환이 끝난 뒤 한 번 돎. `principal_loss_notice`와 근거 위치가 겹치는 `key_risk_phrases` 원소를 지움(「추출 필드 목록」 필드 규칙 2). 실패 단계가 아니므로 `reason_code`를 쓰지 않음
7. 적재 검증: `status`와 `result_status`의 대응이 「상태값」 표와 같음. `FOUND`면 `value`·`evidence` 있음, 아니면 `value` null·`evidence` 빈 배열. `NOT_FOUND`면 `checked_section_ids` 있음. `reason_code`는 「결측 표기」 목록 안

### 입력 참조 (`request.json`)

| 키 | 내용 |
|---|---|
| `document_id`, `field_name`, `attempt_no` | `llm_field_extraction` 유일키 |
| `prompt_id`, `prompt_sha256`, `model_name`, `model_params` | 프롬프트 설정 파일 식별과 모델 파라미터. 해시 규칙은 칼럼과 같음 |
| `inputs[]` | `{raw_object_id, raw_sha256, parser_version, section_ids 또는 char 범위}`. 잇는 순서가 곧 텍스트 순서 |
| `input_text` | 보낸 문서 텍스트. `inputs` 순서로 빈 줄 하나(`\n\n`)로 이음 |
| `input_sha256` | `input_text`의 UTF-8/LF 바이트 sha256. 정규화 없음 |
| `reused_from` | 재사용한 경우만. 원래 행의 `{run_id, extraction_id}`(위 「재사용한 결과」) |
| `fee_table` | `fee_structure` 입력에 수수료 표 정리본을 붙인 경우만. `{path, sha256}`(data_root 기준 경로와 파일 바이트 해시). 정리본 텍스트는 `input_text`에 들어 있어 `input_sha256`에 포함됨 |

- 해시 규칙과 재호출 생략 조건은 [원본 보관 규칙](storage-and-failure-rules.md) 「LLM 호출 저장」
- 프롬프트 템플릿에 문서별 값을 변수로 넣지 않음. `prompt_sha256`은 템플릿 파일 해시라 변수 값이 바뀌어도 재호출 생략 키가 같아짐. 작성기준일 같은 문서 칼럼 값이 필요하면 `input_text`에 넣어 `input_sha256`에 포함시킴

### 예시

필드 이름은 예시용. 필드 이름은 추출 필드 확정 뒤 필드별 정의에서 정함.

`request.json`

```json
{
  "document_id": 123,
  "field_name": "principal_loss_notice",
  "attempt_no": 1,
  "prompt_id": "principal_loss_notice:v1",
  "prompt_sha256": "…64자…",
  "model_name": "claude-sonnet-5-5",
  "model_params": {"temperature": 0},
  "inputs": [
    {"raw_object_id": 456, "raw_sha256": "…64자…", "parser_version": "pdfplumber-0.11_prep-8", "section_ids": [7891, 7892]}
  ],
  "input_text": "…절 7891 텍스트…\n\n…절 7892 텍스트…",
  "input_sha256": "…64자…"
}
```

`value_json` — 값 있음

```json
{
  "contract_version": 1,
  "field_name": "principal_loss_notice",
  "status": "FOUND",
  "value": "투자원금의 손실이 발생할 수 있으며",
  "raw_text": "투자원금의 손실이 발생할 수 있으며",
  "reason_code": null,
  "evidence": [
    {"section_id": 7891, "char_start": 1204, "char_end": 1223, "quote": "투자원금의 손실이 발생할 수 있으며"}
  ],
  "checked_section_ids": [],
  "notes": null
}
```

`value_json` — 문서에 없음

```json
{
  "contract_version": 1,
  "field_name": "principal_loss_notice",
  "status": "NOT_FOUND",
  "value": null,
  "raw_text": null,
  "reason_code": "NOT_IN_DOCUMENT",
  "evidence": [],
  "checked_section_ids": [7891, 7892],
  "notes": null
}
```

`value_json` — 미적용

```json
{
  "contract_version": 1,
  "field_name": "redemption_terms",
  "status": "NOT_APPLICABLE",
  "value": null,
  "raw_text": null,
  "reason_code": "OUT_OF_SCOPE",
  "evidence": [],
  "checked_section_ids": [],
  "notes": "환매금지형 집합투자기구라 환매 조건 없음"
}
```

`value_json` — 판정 불가

```json
{
  "contract_version": 1,
  "field_name": "fee_structure",
  "status": "UNDETERMINED",
  "value": null,
  "raw_text": null,
  "reason_code": "AMBIGUOUS",
  "evidence": [],
  "checked_section_ids": [],
  "notes": "요약 정보 총보수 연 0.95%, 제2부 13절 총보수 연 0.85%"
}
```

`value_json` — 실패

```json
{
  "contract_version": 1,
  "field_name": "key_risk_phrases",
  "status": "FAILED",
  "value": null,
  "raw_text": null,
  "reason_code": "PARSE_FAILED",
  "evidence": [],
  "checked_section_ids": [],
  "notes": "응답이 JSON이 아님. 원응답은 response.json"
}
```

### 미결

| 질문 | 결정 주체 | 필요 시점 |
|---|---|---|
| 표지(HTML) 출처 필드의 근거 형식 | 필드별 정의 | 추출 필드 확정 뒤 |
| 프롬프트 설정 파일 위치·버전 규칙 | 데이터 엔지니어링·인프라(주영) | 추출 모듈 구현 때 |
| 조회용 view(NOT_FOUND와 값 있음 구분) 이름·위치 | 데이터 엔지니어링·인프라(주영) | 추출 모듈 구현 때 |

## CDI 출력 요구

- 두 파트 출력: 09-29 팀 논의 결론, 9차 미팅(09-30) 확정
  - 문서 1건의 CDI 결과를 파트 A와 파트 B 두 출력으로 냄. 한 숫자로 합산하지 않음
  - 파트 A(고지 점검) = 축 4 고지 충실도. 금융소비자보호법(금소법) 19조 항목별 판정
    - 항목마다 item_key, status(있음/없음/판정 불가, 적용 대상 아님은 따로), 근거 위치(절·문자 범위), 감점 표현 후보와 그 위치
    - 합산 점수·백분위 없음
  - 파트 B(읽기 난이도) = 파일럿 전 축 1 언어 복잡도·축 2 용어 부담 합산(10-04). 축 3 구조 접근성은 파일럿 뒤 새 버전에서 다시 넣음
    - 그 버전의 축 각각의 원값·[0,1] 변환값, 가중 합산값, 같은 상품군 × 위험등급 층 안 백분위, 고칠 곳의 위치
    - 가중치 값은 11-12 원점수 산출 전 다빈 제안·팀 승인(9차 미팅). 파일럿 전 출발점은 축 1·2 각 1/2. 출력에 파트 B 지표 버전(metric_key)과 가중치 버전을 함께 기록
    - 축 하나라도 판정 불가이면 합산값과 백분위도 판정 불가(「결과 상태와 결측」 「축 안 결측」). 그 버전에 없는 축은 결측이 아님
    - 그 버전에 없는 축(파일럿 전 축 3)은 axes에 남기고 status `NOT_IN_VERSION`으로 표시. 출력 전용 값이며 score 행은 만들지 않음. 출력 모양을 버전과 무관하게 유지하기 위함
    - 2-1·2-2에는 사전에 없는 단어(미분류)의 종류 수·목록·사전 버전을 함께 기록. 미분류는 2-1 분모에만 들어감
  - 작성기준 항목 점검(10-02 변수표) = 파트 A 옆 별도 출력, 파트 B에 합산하지 않음
    - 투자설명서: 작성기준 17~22장 항목 중 있는 개수와 못 찾은 항목명(3-1a), 표지 다음 페이지 유의사항 위치 준수(3-1b-①, 작성기준 17-1-6), 작성기준 조문 순서와 다른 항목명(3-1b-②, 점수 아닌 메모)
    - 간이투자설명서: 작성기준 제25장 21개 항목 중 있는 개수, 자리·순서가 작성기준과 다른 항목명(간이 3-1a·3-1b)
    - 해당 없는 항목은 사유와 함께 따로 표시하고 누락으로 세지 않음. 비교한 작성기준 판(시행일)을 함께 기록
    - 펀드에 간이투자설명서 대표가 없으면 간이 점검만 판정 불가(SUMMARY_NOT_FOUND). 파트 A·B는 그대로 냄
  - 산식·검증: [점수 저장과 비교 모집단](scoring-and-population.md) 「CDI와 고지 충실도」·「검증」
- 결과 상태 5종 × 정규화 상태 3종 조합을 API가 `score: number|null`로 합치면 0/계산 불가/해당 없음 구분 불가
- 응답 envelope에 status·reason 필수. 파트 A 항목과 파트 B 각 값에 모두 적용
- 응답 envelope 제안(backend 관점, 승인 아님). 09-29 결론에 맞춰 두 파트 구조로 갱신

```json
{
  "part_a_disclosure": {
    "items": [
      {
        "item_key": "disclosure_item_07",
        "status": "MET | UNMET | NOT_APPLICABLE | UNDETERMINED",
        "reason": "...",
        "evidence": [{"quote": "...", "section_id": 0, "char_start": 0, "char_end": 0}],
        "penalty_phrases": [{"phrase": "...", "section_id": 0, "char_start": 0, "char_end": 0}]
      }
    ]
  },
  "part_b_readability": {
    "axes": [
      {"axis": 1, "result": {"status": "...", "value": null, "reason": "..."}, "transformed": null},
      {"axis": 2, "result": {"status": "...", "value": null, "reason": "..."}, "transformed": null},
      {"axis": 3, "result": {"status": "NOT_IN_VERSION", "value": null, "reason": "파일럿 전 버전에는 축 3 없음"}, "transformed": null}
    ],
    "metric_key": "...",
    "weights_version": "...",
    "result": {"status": "...", "value": null, "reason": "..."},
    "normalization": {
      "status": "...", "percentile": null, "reason": "...",
      "population": {"key": "...", "member_count": 0, "minimum_required": 30}
    },
    "fix_locations": [{"axis": 1, "quote": "...", "section_id": 0, "char_start": 0, "char_end": 0}]
  },
  "drafting_standard_check": {
    "prospectus": {
      "standard_effective_date": "...",
      "result": {"status": "...", "found": 0, "required": 0, "reason": "..."},
      "missing_items": ["..."],
      "position_check": {"status": "MET | UNMET | UNDETERMINED", "item": "투자결정시 유의사항(표지 다음 페이지)", "reason": "..."},
      "order_differs_items": ["..."],
      "not_applicable_items": [{"item": "...", "reason": "..."}]
    },
    "summary_prospectus": {
      "standard_effective_date": "...",
      "result": {"status": "...", "found": 0, "required": 21, "reason": "..."},
      "missing_items": ["..."],
      "order_differs_items": ["..."],
      "not_applicable_items": [{"item": "...", "reason": "..."}]
    }
  }
}
```

- 예시의 `disclosure_item_07`은 이름 형식 예시. 실제 item_key 목록은 금소법 19조 항목 확정 뒤 정함
- `drafting_standard_check`는 10-02 변수표의 작성기준 항목 점검(3-1a, 3-1b-① 위치 준수와 3-1b-② 순서 메모, 간이 3-1a·3-1b)을 담는 자리. `order_differs_items`는 점수가 아닌 메모. 필드 이름은 제안이며 확정 형식이 아님
- 예시의 `evidence`·`penalty_phrases`·`fix_locations` 위치 형식(section_id, char_start, char_end)은 결정 요청 B11 안 1로 확정(10월 3일, [데이터 테이블·ERD 설계](data-model.md) 「두 파트 출력의 저장 계약」). 필드 이름(`evidence`·`penalty_phrases`·`fix_locations`)은 제안이며 확정 형식이 아님
- `fix_locations`와 `drafting_standard_check`는 12월 16일 산출물 동결 때 구현되지 않았고, 예비 기간(12월 24일 ~ 2027년 1월 6일)에 만든다(12월 26일 PM 결정). `fix_locations`는 축 1·2 원지표 계산 코드가, `drafting_standard_check`는 작성기준의 필수 항목 목록 파일이 먼저 필요하다
- 상태 정의: [점수 저장과 비교 모집단](scoring-and-population.md) 「결과 상태와 결측」
- 식별자
  - 공개 가능: document_id, product_id, fund_key, distributor_id, section_id(v2.2: 키가 원본 파일 × 파서 버전이라 run 불필요)
  - run 파라미터 동반: run_id, metric_key
  - 내부 전용·노출 금지: score_id, target_key, raw_object_id, 파일 경로
  - 근거 구간은 서버가 `section_id` + char 범위 + 인용 텍스트로 해석해 전달(B11 안 1)
  - 규칙 정본: [스키마 명세](schema-catalog.md) 「공개 식별자 규칙」
- 출력 문구: 확인 가능한 사실로만 씀. 「제재 가능성」 같은 추정 표현 대신 「19조 N번 항목을 문서에서 찾지 못함」(09-29 팀 논의 결론, 9차 미팅(09-30) 확정)
- 승인 점수만 거르는 조회 계층(`is_official` ∧ `APPROVED`)과 서빙 API 계약: 09-30 결정 대기(검토 번호 B5, [데이터 테이블·ERD 설계](data-model.md) 「미결」)
- 기존 수집 API 명세(데이터 소스 명세)는 대시보드 서빙 계약이 아님. 드릴다운을 소비할 계약은 저장소에 없음

## 스키마에 먼저 들어간 모양

- 아래 4개는 v2(09-23)에서 데이터베이스 Schema에 먼저 들어감
- 3단계에서 확정·수정 대상. 현재 모양을 최종 계약으로 간주하지 않음

| 항목 | 현재 모양 | 정의 위치 |
|---|---|---|
| score_payload v2 | `contract_version`, `unit`, `items[{item_key,status,reason,evidence[{section_id,char_start,char_end}]}]`(v2.2: B11 안 1, member_id·block_id 제거), `applicable_count`, `assessed_count`, `coverage`, `preprocessing` | [점수 저장과 비교 모집단](scoring-and-population.md) 「고지 항목 판정」. 저장 계약은 항목별 score 행 기준으로 바뀜([데이터 테이블·ERD 설계](data-model.md) 「두 파트 출력의 저장 계약」 참조). 근거 위치는 B11 안 1로 확정되어 `evidence[{section_id,char_start,char_end}]` 형식만 씀(`member_id`는 쓰지 않음) |
| target_key | `{contract_version:3, target_type, anchor, selection_policy_version}`(v2.2: members 제거)의 정규 JSON SHA-256. run 안 재시도 멱등성 키, 공개 ID 아님 | [데이터 테이블·ERD 설계](data-model.md) 「절과 점수 대상」 |
| 구조 manifest | `{contract_version,raw_sha256,parser_version,canonical_text_sha256,structure_status,table_split_status,blocks,missing_regions}`(주요 필드. 전체는 데이터 처리 요구 명세 4-6) | [데이터 테이블·ERD 설계](data-model.md) 「원본·수집 시도·추출」 |
| 평가 protocol_manifest | 문서쌍·target_ids·문항/정답/채점기준·조건·반복·프롬프트·계획 응답 슬롯(evaluation 표는 v2.2에서 연기) | [데이터 테이블·ERD 설계](data-model.md) 「예약 계약(승인 뒤 추가)」 |

- 6관점 검토 지적: 미정 상태에서 3단계 계약을 스키마가 먼저 정함. 정규 JSON 규칙을 RFC 8785로 고정할지는 09-30 결정 대기(검토 번호 B7)

## 검증 설계 재검토 입력

- 상태: 이 절의 「분쟁 상품군의 CDI가 더 높은지 검정」과 판매사 단위 제재 대조는 09-29 결론으로 정답지 용도 폐기(09-29 팀 논의 결론, 9차 미팅(09-30) 확정). 남는 쓰임은 CDI 완성 뒤 외부 기준 변수로 비교만. 아래 내용은 판단 근거 기록으로 보존
- 현행 검증 설계: [점수 저장과 비교 모집단](scoring-and-population.md) 「검증」(축 4는 제재문 사건 단위, 파트 B는 사람 이해도 조사. 파일럿 전 파트 B는 축 1·2)

### 분쟁조정 라벨이 성립하지 않는 이유

- 상태: 09-29 결론으로 정답지 용도 폐기. 분쟁조정 결정문의 현행 용도는 고지 감점표 표현의 재료
- 09-14 공유 전제·팀 용어 사전의 검증 방법: 「분쟁 상품군의 CDI가 더 높은지 검정」
- 분쟁조정 결정문은 상품·판매사·운용사 모두 마스킹
  - 마스킹 기호 4종: `●` `○` `▣` `▤`
  - 표본: 결정문 8건 → 글 8개의 첨부 15건 전부 확인(1만~2만 4천 자)
  - 상품도 판매사도 붙일 수 없음 → 위 검정 성립하지 않음
- 더 근본적인 불일치: 분쟁조정은 대부분 사모펀드 투자제안서, 측정 대상은 공모 투자설명서
- 남은 가능성: 업종(증권·은행·보험·카드·손해보험)은 남음 → 판매 채널 유형 축으로 사용 가능. 채택 여부는 3단계 사안
- 본문에 남는 상품 유형(「전문투자형 사모투자신탁」 등)만으로 상품군 수준 대조가 가능한지 미확인
- 분쟁·제재 187건 전건 수동 확인을 전제로 한 라벨 200건 표본은 분쟁조정 187건을 수동으로도 붙일 수 없어 재설계 필요([매칭 규칙](matching-rules.md) 「라벨 200건 표본 요건」)
- 근거: [조인 키 확인 기록](records/phase1-erd/join-key-checks.md) 「분쟁조정 마스킹」

### 제재공시 = 판매사 단위 신호

- 상태: 09-29 결론으로 정답지 용도 폐기. 남는 쓰임은 CDI 완성 뒤 외부 기준 변수로 비교만(제재 종류 좁힘·2021년 이후·판매사 규모 통제). 제재문의 현행 용도는 축 4 사건 단위 검증. 검증 자료인지 기준인지는 확인대기(9차 미팅): 분석·리서치(민석), 2026-10-04
- 제재공시는 판매사명 실명(`finInstName`), 상품명 마스킹(`㉮펀드`)
- CDI를 상품에 붙이는 축과 제재를 판매사에 붙이는 축은 층이 다름. 검증 설계에서 같은 축으로 두지 않음
- 경영유의사항 API: 판매사 단위 라벨 후보. 상품에는 붙지 않으므로 「CDI 평균이 높은 판매사가 조치를 많이 받는다」 형태의 약한 대조
- 근거: [조인 키 확인 기록](records/phase1-erd/join-key-checks.md) 「제재공시」

### 제재공시 기반 분석의 형태 (09-20 기록)

- 상태: 09-29 결론으로 정답지 용도 폐기. 남는 쓰임은 CDI 완성 뒤 외부 기준 변수로 비교만. 아래 설계와 위험 표는 기록으로 보존
- 폐기 사유 4가지(09-29): 제재 사유 대부분이 설명서와 무관, 펀드 설명서 작성 주체는 판매사가 아니라 운용사, 제재가 대형사에 편중, 게시판 자료가 2000년부터라 CDI 기준일과 시기 불일치. 같은 표로 보정하고 검정하면 순환

- 성립하는 형태: 상품·절 단위 CDI를 판매사 단위로 재집계(판매사가 파는 펀드들의 CDI 중앙값 등) → 제재 이력과의 연관을 보는 판매사 단위 탐색 분석
- 적합한 방법: 비모수 검정(Mann-Whitney U), 제재 건수를 종속변수로 한 포아송·음이항 회귀(표본이 작고 치우칠 것으로 예상)
- 결론: 상품 수준 검정을 판매사 수준 약한 연관 분석으로 낮춤. 인과가 아닌 탐색적 신호로만 보고

| # | 주의할 점 | 내용 |
|---|---|---|
| 1 | 생태학적 오류 | 판매사 수준 상관을 「CDI 높은 상품이 문제」로 확장 불가. 보고서에 「판매사 단위 신호」 명시 |
| 2 | ETF 제외 | 09-20 기록: 판매사별 펀드 소스가 ETF 0건이라 판매사 집계 불가. 09-22 정정: 은행 채널만 0건, 증권사 6건 → [확인 필요: ETF 판매사 축 결론 재작성] |
| 3 | 의사 반복(pseudo-replication) | 한 펀드가 여러 판매사에 걸려 같은 CDI가 여러 판매사 평균에 중복 반영. 판매사 간 독립성이 깨져 단순 p값 과신 금지 |
| 4 | 시간 순서 | 제재는 `actReqDate` 시점 사건, CDI는 `baseline_date` 스냅숏. 제재 이전의 CDI를 봐야 해석 성립 |
| 5 | 개념적 거리 | 제재 사유에 구두 설명 문제 등 문서와 무관한 것이 많음. CDI와 제재의 이론적 연결이 약하다는 점을 해석에 명시 |
| 6 | 선택편향 | 외은지점·저축은행은 판매사 표에 없음. 「매칭 실패」가 아니라 「대상 외」로 분류해야 실패율이 실제보다 크게 나오지 않음. 게시판 전체 중 자산운용 업권 건수 미확인 → 표본 크기 사전 계산 필요 |

## 미결

| 질문 | 결정 주체 | 필요 시점 |
|---|---|---|
| 판매사별 라벨 표(제재공시 기반)의 재료: API 확보 8건으로는 표 불성립. 게시판 경로(2000년 이후 5,735건) 사용 또는 금감원에 API 노출 범위 확인. 09-29 결론으로 라벨 표는 정답지로 쓰지 않음. 게시판 경로는 축 4 검증용 정찰(10~20건)로 용도 변경. 정찰은 데이터 엔지니어링·인프라(주영), 2026-10-04(9차 미팅) | 민석 | 2026-10-07 이전 |
| 제재공시 게시판 전수: 09-14 공유 전제 5,727건 vs 티켓 메모·현황표 5,735건. 조회일 확인 후 다르면 날짜 병기 | 대현·주영 | 2026-10-07 이전 |
| CDI 검증 방법: 「분쟁 상품군 CDI 검정」 폐기와 대체 확정. 09-29 팀 논의 결론, 9차 미팅(09-30) 확정: 정답지 용도 폐기, 축 1~3은 사람·LLM 평가, 축 4는 제재문 사건 단위 검증(제재문 역할은 확인대기: 분석·리서치(민석), 2026-10-04). 정찰은 데이터 엔지니어링·인프라(주영), 2026-10-04(9차 미팅). 남은 것은 정찰 결과와 대조군 선정 기준([점수 저장과 비교 모집단](scoring-and-population.md) 「미결」) | 다빈 | 2026-10-14 |
| 경영유의사항 API를 판매사 단위 라벨 후보로 채택할지. 09-20 안건 결과 기록 없음. 09-29 결론으로 판매사 단위 라벨은 정답지로 쓰지 않으므로 이 용도의 채택 이유가 약해짐 | 팀 / 09-20 회의록 확인 | 2026-09-30 |
| 분쟁조정 업종 정보를 판매 채널 유형 축으로 쓸지 | 다빈 | 2026-10-14 |
| CDI 출력 응답 envelope 채택 여부 | 팀 (서빙 계약 결정과 함께, 검토 번호 B5) | 2026-10-14 |

## 참고

- 제재 API 과거 조회 0건 응답과 미확정 커버리지(최근 24개월 중 2026-09만 8건): [소스별 데이터 현황표](records/phase1-erd/source-profile.md) 「제재 API 과거 조회와 미확정 커버리지」
- 제재공시 인터페이스·결과 필드 13개: [데이터 소스 수집 명세](data-sources.md)
- 스키마: [데이터 테이블·ERD 설계](data-model.md), [스키마 명세](schema-catalog.md)
