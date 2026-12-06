# src/msa/l3/providers.py

LLM 제공자 추상화(`LLMProvider` 프로토콜, `CompletionRequest`/`CompletionResult`), 웹 검색 훅(`SearchTool`), 역할별 검색 예산(`SearchBudget`), 비용 장부(`CostLedger`), 모델 배치(`ModelConfig`)와 크레딧 정책(`enforce_api_credit_models`)을 담는다. 구현은 `AnthropicProvider`(크레딧, haiku 만)·`MockProvider`·`FixtureProvider` 셋이 여기 있고, `ClaudeCodeProvider` 는 `make_provider` 가 지연 임포트한다.
L3 뿐 아니라 L2·L4·L3.5 의 LLM 단계(`l2/analyst`·`l4/analyst`·`l35/analyst`)와 증거 트리아지가 이 계약을 공유한다. 파이프라인은 `complete()` 만 부른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `ROLES`·`SEARCH_BUDGET_PER_ROLE` | 4역할 · `15` | 상수 | — | `CostLedger`, `SearchBudget` |
| `ProviderError` | `errors.ProviderError, RuntimeError` (exit 3) | 예외 | — | 전 L3, `cli.research` |
| `NotConfigured`·`BudgetExceeded` | `errors.ProviderError` 하위 | 예외 | — | `StubSearchTool`, `SearchBudget.charge` |
| `Usage` | `(input_tokens, output_tokens, search_queries)` + `add()` | — | — | 전 제공자 |
| `CompletionRequest` | frozen `(role, system, messages, json_schema=None, max_tokens=16000, allow_search=True)` + `as_text()` | — | — | `roles`, `evidence_triage`, `l2/l4/l35 analyst` |
| `CompletionResult` | frozen `(text, usage, model, stop_reason)` + `json()` | `dict` | `ProviderError` | `pipeline.run_roles`, `evidence_triage` |
| `LLMProvider`·`SearchTool` | 프로토콜 | — | — | 타입 |
| `SearchHit` | `(title, url, snippet, date)` | — | — | `SearchTool.search` |
| `StubSearchTool` | `search()` → `NotConfigured`, spec `None` | — | `NotConfigured` | `AnthropicProvider` 기본 |
| `AnthropicWebSearch` | `(allowed_domains=None)` + `provider_tool_spec(max_uses)` | `dict` | — | `make_provider("anthropic")` |
| `SearchBudget` | `(per_role=15)` + `remaining()`·`charge()` + `used: Counter` | — | `BudgetExceeded` | `AnthropicProvider`, `ClaudeCodeProvider`, 테스트 |
| `PRICE_PER_MTOK` | 모델 → (입력, 출력) USD/1M | 상수 | — | `CostLedger.estimated_usd` |
| `CostLedger` | `record()`·`total()`·`estimated_usd()`·`rows()` | — | — | `pipeline.run_research`·`render_report`, `pipeline/run.py` |
| `ModelConfig` | frozen `(top, standard, effort_top, effort_standard)` + `from_env()`·`model_for()`·`effort_for()` | — | — | `ClaudeCodeProvider`, `AnthropicProvider` |
| `API_CREDIT_ALLOWED_MODELS`·`SUBSCRIPTION_MODELS`·`HAIKU_ONLY` | 정책 상수 | 상수 | — | `claude_code`, `evidence_triage` |
| `enforce_api_credit_models` | `(models)` | `None` | `ProviderError` | `AnthropicProvider`, `ClaudeCodeProvider(use_api_key=True)` |
| `AnthropicProvider` | `(models=None, search=None, budget=None, client=None)` + `complete()` | `CompletionResult` | `ProviderError`(거부·절단·모델 정책) | `make_provider("anthropic")` |
| `MockProvider` | `(responses=None, *, model_name)` + `requests` 기록 | `CompletionResult` | `ValueError`(모르는 역할) | `make_provider("mock")`, `--dry-run`, 테스트 |
| `FixtureProvider` | `(root, theme_id)` | `CompletionResult` | `ProviderError`(파일 없음) | `make_provider("fixture")`, 테스트 |
| `make_provider` | `(kind, *, theme_id, fixture_root=None, search=None, record_dir=None)` | `LLMProvider` | `ValueError`(모르는 kind) | `cli.py`(research·L2·L3.5·L4 명령), `pipeline/run.py`, `pipeline/daily.py`, `evidence_triage` |

`_parse_json`·`_strip_trailing_commas` 는 비공개지만 `claude_code.py` 와 `tests/test_l3_providers.py` 가 쓴다.

## 데이터 흐름

**입력**: `CompletionRequest`. 환경변수 `MSA_L3_MODEL_TOP`·`MSA_L3_MODEL_STANDARD`(`ModelConfig.from_env`), `ANTHROPIC_API_KEY`(SDK 가 읽는다). `FixtureProvider` 는 `<root>/<theme>/<role>.json`(기본 `tests/fixtures/l3`)을 읽는다.

**변환**
- `AnthropicProvider.complete`: `model_for(role)` → `messages.create(model, max_tokens, system, messages, output_config={effort[, format=json_schema]}, [thinking=adaptive — haiku 제외], [tools=[web_search(max_uses=remaining)]])`. `stop_reason` 이 `refusal`·`max_tokens` 면 `ProviderError`. 텍스트 블록을 잇고 `usage.server_tool_use.web_search_requests` 를 `budget.used` 와 `Usage` 에 센다.
- `MockProvider`: 역할별 고정 dict 또는 콜러블, 없으면 `roles.default_mock_output`. 토큰은 글자수/4 로 흉내 낸다. 모든 요청을 `requests` 에 남긴다(bear 격리 검사용).
- `_parse_json`: 코드펜스 제거 → `json.loads` → 실패 시 첫 `{` ~ 마지막 `}` → 실패 시 문자열 **밖** 꼬리 쉼표만 지워 재시도 → 그래도 실패면 `ProviderError`.
- `CostLedger`: 역할별 호출 수·토큰·검색 수를 누적하고 가격표로 추정 USD 를 낸다(모르는 모델이면 `None`).

**출력**: `CompletionResult`(메모리). 파일 쓰기 없음.

**오류·종료 코드**: `ProviderError`·`NotConfigured`·`BudgetExceeded` 는 모두 `errors.ProviderError`(exit 3)다. `make_provider` 의 `ValueError`, `MockProvider` 의 `ValueError` 는 `MsaError` 가 아니다.

## 불변식·규칙

- **§2**: 모델 정책을 조용히 낮추지 않는다(`enforce_api_credit_models` 가 거부). 픽스처가 없으면 빈 응답이 아니라 예외. 꼬리 쉼표 보정은 문자열 리터럴 **밖**만 고쳐 증거 원문을 바꾸지 않는다.
- **§3**: `make_provider("anthropic")` 은 검색을 명시하지 않으면 `AnthropicWebSearch` 를 단다 — 검색 없이 돌면 증거가 LLM 기억에 기댄다. `StubSearchTool` 은 호출 시 `NotConfigured` 를 던진다.
- **docs/05 §5·§7.0**: 역할당 검색 예산 15, 크레딧 경로 haiku 전용, 구독 경로는 전부 sonnet(effort 는 bear·referee high 유지).
- 이 모듈의 수치 상수(예산 15, 가격표)는 판정 임계가 아니다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 모듈 안의 문서가 서로 반대를 말한다.** 머리말은 "`bear`·`referee` 는 상위 모델 … 이 배치는 크레딧을 쓰지 않는 경로에만 적용된다" 라고 적고, `API_CREDIT_ALLOWED_MODELS` 주석도 "거기서는 크레딧이 나가지 않으므로 `bear`·`referee` 가 상위 모델을 그대로 쓴다" 라고 적는다. 그러나 바로 아래 `SUBSCRIPTION_MODELS = ModelConfig(top="claude-sonnet-5", standard="claude-sonnet-5", …)` 와 그 주석은 "역할 구분 없이 전부 sonnet" 이다. 코드(sonnet)가 맞고(docs/05 §7.1, `test_subscription_path_is_sonnet_for_every_role`), 앞 두 문장이 낡았다. `ModelConfig` 의 기본값(`top="claude-opus-5"`)은 이제 어느 실행 경로에서도 모델로 쓰이지 않고 effort 기본값만 쓰인다.
2. **[위험 · SUSPECTED] `AnthropicProvider` 가 `pause_turn` 을 다루지 않는다.** 서버 측 웹 검색 도구를 쓰면 긴 턴이 `stop_reason="pause_turn"` 으로 끊겨 돌아올 수 있다. 지금 코드는 `refusal`·`max_tokens` 만 보고, 나머지는 그대로 텍스트를 이어 붙인다. 중간에 끊긴 텍스트는 `json()` 에서 `ProviderError` 가 되므로 은폐는 아니지만, 이어 부르면 끝낼 수 있던 라운드를 exit 3 으로 버린다.
3. **[위험 · SUSPECTED] 예산을 다 쓴 역할에 `max_uses=0` 을 보낸다.** `provider_tool_spec(max_uses=self.budget.remaining(request.role))` 는 남은 예산이 0 이면 0 을 싣는다. API 가 0 을 받지 않으면 400 이 나고, 받으면 검색 없는 도구 선언이 된다. 0 이면 도구를 아예 빼고 그 사실을 로그에 남기는 편이 의도에 맞다.
4. **[개선 · VERIFIED] `CostLedger.rows()` 의 예산 열이 실제 예산이 아니다.** `"search_budget": SEARCH_BUDGET_PER_ROLE` 은 상수 15 를 찍는다. `SearchBudget(per_role=…)` 로 다른 값을 준 실행에서도 리포트는 15 를 말한다. 장부가 쓰인 예산을 함께 들고 있어야 한다.
5. **[개선 · VERIFIED] `estimated_usd()` 가 경로를 구분하지 않는다.** 구독 경로(`ClaudeCodeProvider`)의 모델 이름이 가격표 키와 같으면 크레딧 0 인 실행에도 달러 값이 나오고, 캐시 토큰이 정가 입력으로 곱해진다(pipeline 리뷰 관찰 5). 제공자가 "청구됨/명목" 을 표지로 넘기면 리포트가 구분할 수 있다.
6. **[개선 · VERIFIED] `make_provider` 가 인자를 경로별로 조용히 버린다.** `claude_code` 는 `search` 를, `anthropic` 은 `record_dir` 를 무시한다. `--record` 를 `--provider anthropic` 과 함께 주면 아무것도 녹화되지 않고 경고도 없다. 모르는 `kind` 는 `ValueError` 라 트레이스백이다(CLI 는 문자열 옵션이라 오타가 여기까지 온다).
7. **[좋은 점 · VERIFIED] 꼬리 쉼표 보정이 증거 원문을 건드리지 않는다.** `_strip_trailing_commas` 가 문자열 상태 기계로 리터럴 밖의 `,}`·`,]` 만 지운다. 정규식 전역 치환이 claim 본문의 `", ]"` 까지 고치는 사고를 docstring 이 명시적으로 피한다. 보정 뒤에도 유효한 JSON 이어야만 통과한다.
8. **[좋은 점 · VERIFIED] 크레딧 정책이 한 문에서 걸린다.** `AnthropicProvider.__init__` 과 `ClaudeCodeProvider(use_api_key=True)` 가 같은 `enforce_api_credit_models` 를 부르고, 환경변수 덮어쓰기도 거기서 걸린다. haiku 에는 `thinking` 을 싣지 않는다(실측 400).

## 테스트

- `tests/test_l3_providers.py::test_trailing_commas_do_not_throw_away_a_finished_round` — `_parse_json` 보정.
- `tests/test_l3_pipeline.py`: `test_cost_ledger_counts_and_budget`, `test_search_budget_enforced`, `test_stub_search_raises_not_configured`, `test_anthropic_search_spec_carries_budget`, `test_anthropic_provider_builds_request_and_counts_search`, `test_credit_path_refuses_models_other_than_haiku`, `test_fixture_provider_full_run`, `test_fixture_provider_missing_file_raises`, `test_make_provider_kinds`.
- `tests/test_l3_claude_code.py`: 모델 배치·크레딧 경로. `tests/test_l3_evidence_triage.py`·`tests/test_pipeline_run.py`·`tests/test_pipeline_daily.py` 가 `MockProvider`·`make_provider` 를 쓴다.
- **빈틈**: `pause_turn`(관찰 2), 남은 예산 0(관찰 3), 비기본 `per_role` 의 리포트 표기(관찰 4), `MockProvider` 의 모르는 역할 오류 형식.
