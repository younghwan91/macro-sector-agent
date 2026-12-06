# src/msa/l3/roles.py

L3 네 역할(supply_analyst · catalyst_analyst · bear · referee)의 시스템 프롬프트, 사용자 메시지 조립기, 출력 JSON 스키마를 코드로 고정해 둔 모듈이다. 질문 목록이 바뀌면 커밋에 남도록 파일이 아니라 코드에 둔다.
L3 파이프라인의 요청 생성 단계이고(`pipeline.run_roles`), 역할 산출의 얕은 검사(`check_role_output`)와 `MockProvider` 의 기본 산출(`default_mock_output`)도 여기 있다. L2·L4·L3.5 분석가는 `register_mock_output` 으로 자기 mock 을 이 모듈에 등록한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `EVIDENCE_ITEM_SCHEMA` | evidence 항목 스키마(id·claim·source_url·date·reliability) | 상수 | — | 역할 스키마, `check_role_output` |
| `SUPPLY_SYSTEM`·`SUPPLY_QUESTIONS`·`SUPPLY_SCHEMA` | 고정 질문 6개 | 상수 | — | `supply_request` |
| `CATALYST_SYSTEM`·`CATALYST_QUESTIONS`·`CATALYST_SCHEMA` | 고정 질문 4개 | 상수 | — | `catalyst_request` |
| `BEAR_SYSTEM`·`BEAR_AXES`·`BEAR_SCHEMA` | 공격축 6개 | 상수 | — | `bear_request` |
| `REFEREE_SYSTEM`·`REFEREE_VERDICTS`·`REFEREE_SCHEMA` | 축 2~5 판정 + 논지 | 상수 | — | `referee_request`, `pipeline._check_referee_shape` |
| `supply_request`·`catalyst_request` | `partial(_analyst_request, …)(inputs: ResearchInputs)` | `CompletionRequest` | — | `pipeline.run_roles` |
| `bear_request` | `(inputs: BearInputs)` | `CompletionRequest` | — | `pipeline.run_roles` |
| `referee_request` | `(inputs, *, supply, catalyst, bear, evidence, next_evidence_id)` | `CompletionRequest` | — | `pipeline.run_roles` |
| `ROLE_SCHEMAS` | 역할 → 스키마 | 상수 | — | `check_role_output` |
| `RoleOutputError` | `ValueError` 하위 | 예외 | — | `pipeline` |
| `check_role_output` | `(role, obj)` | `None` | `RoleOutputError` | `pipeline.run_roles`(183행) |
| `MOCK_OUTPUTS` | 역할 → 합성 산출 | 가변 전역 | — | `default_mock_output`, `register_mock_output` |
| `register_mock_output` | `(role, output)` | `None` | `ValueError`(중복) | `l2/analyst.py`·`l4/analyst.py`·`l35/analyst.py` 임포트 시 |
| `default_mock_output` | `(request)` | `dict` | `ValueError`(모르는 역할) | `providers.MockProvider` |

## 데이터 흐름

**입력**: `ResearchInputs`(스코어카드·구성원 재무·케이스·이전 thesis) 또는 `BearInputs`(스코어 없음). 파일·DB·환경변수·네트워크를 직접 읽지 않는다.

**변환**
- `_header`: `# 테마: <이름> (`<id>`) · 기준일 {inputs.asof}` + Sharadar industry 라벨. `inputs.asof` 는 데이터 스냅샷 날짜다(`contracts.ResearchInputs` 의 `decision_date` 와 구분).
- supply·catalyst: 헤더 + L1 스코어카드(`summary_for_prompt`) + 구성원 재무 + 케이스 few-shot + 고정 질문 + 증거 번호 안내(역할 안에서 1..n).
- bear: 헤더 + `cycle_class` + 구성원 재무 + 케이스. 스코어카드·순위·이전 thesis 는 넣지 않는다. 시그니처가 `BearInputs` 라 타입으로 막힌다.
- referee: 헤더 + 스코어카드 + 축1 입력 블록(L1 값 그대로, contested 안내 문구) + 구성원·이전 thesis(`_fmt_prior`)·케이스 + supply·catalyst·bear 산출(각각 `evidence` 제외) + 전역 번호 통합 증거 목록 + "새 증거는 id `next_evidence_id` 부터".
- `check_role_output`: 스키마 `required` 키 존재, `evidence` 가 배열인지, 각 항목이 dict 이고 필드 5개를 갖췄는지만 본다.
- `default_mock_output`: 요청 텍스트에서 `기준일 (\d{4}-\d{2}-\d{2})`·`# 테마: (.+?) \(`` 를 읽어 `{asof}`·`{theme}`·`{year}` 를 채운다.

**출력**: `CompletionRequest`(메모리). 파일을 쓰지 않는다.

**오류 경로**: `RoleOutputError`·`register_mock_output`/`default_mock_output` 의 `ValueError` 는 `MsaError` 가 아니다 — `cli.research` 에서는 트레이스백, `pipeline/run.py` 의 월간 루프에서는 테마별 예외로 잡힌다.

## 불변식·규칙

- **§3**: `_COMMON_RULES` 가 "네 기억은 증거가 아니다", URL·날짜 없는 주장 금지, 원문 대조 없는 수치는 high 금지, 라이브 대시보드 URL 에 시점 값 붙이기 금지(2026-08-29 실측 사례)를 모든 역할에 싣는다. 형식 강제는 `schema.py` 가 한다.
- **§4**: "종목을 추천하지 않는다 … 목표주가·비중·매수/매도 언급 금지", referee 에게 "종목을 고르지 않는다. claim 에 종목명을 쓰지 않는다".
- **§5**: referee 프롬프트가 "invalidations … 비면 저장되지 않는다" 를 알리고, 스키마가 `action` enum(`exit|halve|freeze_ladder`)을 건다. 비었는지 검사는 `schema.py`.
- **bear 격리**(docs/05 §2): bear 는 스코어·순위를 모른다는 사실을 프롬프트와 타입 둘 다로 보장한다.
- **§1**: `DEBT_24M_TO_MCAP_MAX` 를 `gates` 에서 가져와 프롬프트에 박는다 — 임계의 단일 출처. 이 모듈은 임계를 새로 두지 않는다.

## 심층 리뷰

1. **[위험 · VERIFIED] 판정일(`decision_date`)이 어느 프롬프트에도 없다.** `_header` 는 `기준일 {inputs.asof}` 만 싣는다. `asof` 는 스토어 스냅샷 날짜이고 스토어는 2026-09-10 에 멈춰 있다(CLAUDE.md). catalyst 는 "향후 12개월의 정책·규제 … 이벤트" 와 `policy_calendar`("향후 12개월") 를 묻는데, 그 "향후" 의 기준이 프롬프트상 데이터 날짜뿐이다. 판정일이 몇 달 뒤면 이미 지난 이벤트를 "예정" 으로 적거나, 모델이 스스로 오늘 날짜를 가정한다. `schema.R_EVIDENCE_FUTURE` 는 `decision_date` 로 재므로 검증과 프롬프트가 서로 다른 날짜를 기준으로 한다. 헤더에 "데이터 기준일 X · 판정일 Y" 를 함께 싣는 편이 docs/05 §6.9 의 분리 취지에 맞다.
2. **[위험 · VERIFIED] referee 스키마가 프롬프트가 금지한 `death` 를 허용한다.** `REFEREE_SYSTEM` 은 capital_cycle 에 "cycle/warning 만 내고 death 는 내지 않는다", cost_curve 에 "death 는 내지 않는다" 라고 적지만, 두 축 모두 `_AXIS_OUT` 의 `"enum": list(REFEREE_VERDICTS)`(death 포함)를 쓴다. 구조화 출력 경로(`anthropic`)에서도 death 가 허용되고, `gates` 는 그 death 를 아무 데도 반영하지 않는다(gates 리뷰 관찰 2). 축별로 `enum` 을 좁힌 `_axis_out` 변형을 쓰면 크레딧 경로에서는 API 가, 구독 경로에서는 `schema.py` 검사가 막을 수 있다.
3. **[개선 · SUSPECTED] referee 가 이전 확신도와 게이트 결과를 본다.** `_fmt_prior` 는 이전 thesis 의 `cycle_confidence`·`gate_result` 를 그대로 넘긴다. 목적(표류 기록)에는 claim·mechanism·triggers·invalidations 면 충분하고, 이전 수치는 referee 의 축 판정을 이전 결과 쪽으로 끌어당길 수 있다(닻 효과). 확신도·게이트는 코드가 계산하므로 referee 가 알아야 할 이유가 프롬프트에 적혀 있지 않다. 효과 크기는 측정된 적이 없어 SUSPECTED 로 둔다.
4. **[개선 · VERIFIED] `RoleOutputError` 가 `ValueError` 다.** 역할 산출이 required 키를 빠뜨리면 이는 "스키마 거부" 에 해당하는데, `errors.Rejected`(exit 2)가 아니라 `ValueError` 라서 `msa research` 는 트레이스백으로 끝난다. 같은 성격의 `pipeline._check_referee_shape` 와 결과가 다르다(pipeline 리뷰 관찰 3).
5. **[개선 · VERIFIED] `check_role_output` 의 docstring 에 포맷터가 남긴 따옴표가 박혀 있다.** `"""얕은 검사 — … 깊은 검증은 thesis 단계(`schema.py`)가 "` 다음 줄 `"한다."""` 로, 문자열 연결이 아니라 docstring 안에 `" "` 가 그대로 들어간다. 동작에는 영향이 없다.
6. **[개선 · VERIFIED] `register_mock_output` 은 모듈 전역을 바꾸고 중복이면 던진다.** L2·L4·L3.5 분석가 모듈이 임포트 시점에 등록하므로, 같은 프로세스에서 그 모듈을 `importlib.reload` 하면 `ValueError` 가 난다. 등록 방향을 뒤집어 L3 가 L2·L4 를 임포트하지 않게 한 설계 의도(docstring)는 맞고, `tests/test_l4_analyst.py::test_mock_role_is_registered_once` 가 중복 방지를 잰다.
7. **[좋은 점 · VERIFIED] bear 격리가 타입 수준이다.** `bear_request(inputs: BearInputs)` 이고 `BearInputs` 에는 스코어카드 속성이 없다. 프롬프트도 "스코어보드에서 몇 위인지 … 모른다" 를 명시하고, referee 에게는 "bear 산출 (독립 컨텍스트에서 생성됨 — L1 스코어를 보지 않았다)" 를 붙인다. `test_bear_prompt_hides_l1_score`·`test_bear_view_contract_has_no_score_attributes` 가 잰다.
8. **[좋은 점 · VERIFIED] 축 1 을 referee 에게서 빼앗았다.** 축1 은 L1 값 블록을 "다시 판정하지 않는다" 로 넘기고, referee 의 몫은 contested 일 때의 서술 판정(`referee_ruling`)과 그 증거 번호뿐이다. 스키마의 `unit_demand` 에는 `verdict` 필드 자체가 없다.
9. **[좋은 점 · VERIFIED] 구조화 출력 제약을 정직하게 나눴다.** `horizon_months` 의 길이 2 는 API 가 `minItems` 를 0/1 만 받으므로 프롬프트로 지시하고 `schema.R_HORIZON` 이 저장을 거부한다고 주석에 적었다.

## 테스트

- `tests/test_l3_pipeline.py`: `test_bear_case_is_verbatim_from_bear`, `test_bear_prompt_hides_l1_score`, `test_bear_view_contract_has_no_score_attributes`, `test_same_round_rerun_sees_the_prior_output`, Mock 전체 경로.
- `tests/test_l3_claude_code.py::test_prompt_carries_schema_and_date_rule`, `test_subscription_path_is_sonnet_for_every_role`.
- `tests/test_l4_analyst.py::test_mock_role_is_registered_once`, `tests/test_hedge_fund_invariants.py::test_mock_outputs_are_all_marked_synthetic`.
- **빈틈**: referee 스키마의 축2·축4 death 허용(관찰 2), 판정일 미전달(관찰 1), `check_role_output` 의 각 거부 분기를 직접 재는 단위 테스트가 없다(파이프라인 경로로만 간접).
