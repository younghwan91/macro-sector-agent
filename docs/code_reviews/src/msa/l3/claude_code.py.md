# src/msa/l3/claude_code.py

`LLMProvider` 계약의 네 번째 구현이다. 로컬 `claude -p … --output-format json` 하위 프로세스로 역할 하나를 부르고, 하위 프로세스 환경에서 `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN` 을 지워 구독 인증(API 크레딧 0)으로 돌게 한다.
L3 `msa research` 의 기본 제공자(`--provider claude_code`)이며, `l2/analyst`·`l4/analyst`·`l35/analyst`·`l3/evidence_triage` 도 `make_provider("claude_code")` 를 거쳐 이 클래스를 쓴다. 구조화 출력이 없으므로 스키마를 프롬프트로 주고 최상위 `required` 만 확인한 뒤 1회 재시도한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `ALLOWED_TOOLS` | `("WebSearch","WebFetch")` | 상수 | — | 내부 `_argv` |
| `DENIED_TOOLS` | `("Bash","Edit","Write","NotebookEdit","Task","Agent")` | 상수 | — | 내부 `_argv`, `tests/test_l3_claude_code.py` |
| `DEFAULT_TIMEOUT_S` | `900` | 상수 | — | 생성자 기본값 |
| `ClaudeCodeProvider.__init__` | `(models=None, budget=None, *, binary="claude", timeout_s=900, max_retries=1, use_api_key=False, cwd=None, record_dir=None, theme_id="")` | — | `ProviderError`(실행 파일 없음 · 크레딧 경로에 haiku 외 모델) | `providers.make_provider` |
| `ClaudeCodeProvider.complete` | `(request: CompletionRequest)` | `CompletionResult` | `ProviderError`(시간 초과 · 비정상 종료 · `is_error` · `max_tokens` 절단 · 재시도 후 JSON/필수 키 실패) | `l3/pipeline.run_roles`, `l3/evidence_triage.run_triage`, `l2/analyst`·`l4/analyst`·`l35/analyst`(`make_provider` 경유) |
| `ClaudeCodeProvider.name` | `"claude_code"` | 클래스 속성 | — | `pipeline.render_report`(제공자 표기) |
| `ClaudeCodeProvider.notional_usd` | 누적 float | 속성 | — | `tests/test_l3_claude_code.py` |

비공개(`_child_env`·`_schema_instruction`·`_search_instruction`·`_flatten`·`_missing_required`·`_Envelope`·`_work_dir`·`_argv`·`_run_once`·`_record`)는 테스트가 직접 부른다(`test_api_key_is_stripped_from_child_env` 등).

## 데이터 흐름

**입력**
- `CompletionRequest`(role · system · messages · json_schema · allow_search).
- 환경변수: `MSA_L3_MODEL_TOP`·`MSA_L3_MODEL_STANDARD`(구독 경로 모델 덮어쓰기), `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN`(하위 프로세스에서 제거 대상).
- 하위 프로세스: `shutil.which(binary)` 로 찾은 `claude` 실행 파일. `cwd` 는 `tempfile.mkdtemp(prefix="msa-l3-")` 로 만든 중립 디렉터리(저장소 CLAUDE.md 오염 방지).

**변환**
1. `_flatten` 이 messages 를 단일 프롬프트로 잇는다(user 외 역할은 `[role]` 머리 표기).
2. `_schema_instruction` 이 JSON Schema 전문을 코드펜스로 붙인다. `allow_search` 면 `_search_instruction(budget.remaining(role))` 가 검색 예산과 "문서 발행일을 적어라" 규칙을 붙인다.
3. `_argv` 가 `--model`·`--effort`(`ModelConfig.model_for/effort_for`), `--disallowed-tools`, `--no-session-persistence`, `--append-system-prompt`, 검색 허용 시 `--allowed-tools` 를 단다.
4. `_run_once` 가 `subprocess.run(..., env=_child_env(...), cwd=_work_dir(), timeout=timeout_s)` 로 돌리고 `_Envelope.parse` 로 봉투를 읽는다. 토큰은 캐시 생성·읽기를 입력에 합산한다.
5. `complete` 가 `budget.used[role]` 에 실제 검색 수를 더하고 예산 초과면 경고 로그만 남긴다(CLI 는 `max_uses` 를 강제할 수 없음). `_parse_json` → dict 확인 → 최상위 `required` 확인. 실패하면 오류 문구를 프롬프트 끝에 붙여 재호출한다.
6. 성공하면 `_record` 가 `record_dir/<theme>/<role>.json` 에 `{model, provider, usage, notional_usd, output}` 를 쓴다(`FixtureProvider` 재생 형식).

**출력**
- `CompletionResult(text=json.dumps(obj), usage=누적 Usage, model=modelUsage 첫 키, stop_reason)`.
- 선택 파일: `<record_dir>/<theme>/<role>.json`.

**오류·종료 코드 경로** (`src/msa/errors.py`)
- 모든 실패는 `providers.ProviderError`(= `errors.ProviderError`, exit 3)다. `msa research` 는 이것을 잡아 종료 코드 3 으로 끝낸다(`cli.research`).
- 재시도는 **파싱·필수 키 실패에만** 적용된다. 시간 초과·`is_error`·`max_tokens` 는 즉시 3 으로 끝난다.

## 불변식·규칙

- **§2 조용한 절단 금지**: 빈 응답으로 진행하지 않는다(`_Envelope.parse` 가 `{` 없음에 예외), `max_tokens` 절단을 오류로 올린다, 권한 거부(`permission_denials`)와 검색 예산 초과를 경고로 남긴다.
- **§3 출처**: `_search_instruction` 이 "각 근거에는 출처 URL 과 그 문서의 발행일" 을 지시한다. 강제는 `schema.py` 가 한다.
- **§8·안전**: 도구는 `WebSearch`·`WebFetch` 만 열고 `Bash`·`Edit`·`Write`·`Task`·`Agent` 는 금지 목록에 둔다. 리서치 역할이 저장소를 고칠 경로가 없다.
- **크레딧 정책(docs/05 §7.0)**: `use_api_key=True` 면 `enforce_api_credit_models` 가 haiku 외 모델을 거부한다. 조용히 낮추지 않는다.
- 이 모듈은 임계값을 갖지 않는다. `DEFAULT_TIMEOUT_S`·`max_retries=1` 은 운영 상수다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 모듈 docstring 이 실제 기본 모델 배치와 반대로 적혀 있다.** 머리말은 "기본 경로에는 그 제한이 없다 — 크레딧이 나가지 않으므로 `bear`·`referee` 가 상위 모델을 그대로 쓴다" 라고 적는다. 그러나 `__init__` 의 기본 분기는 `top=os.environ.get("MSA_L3_MODEL_TOP", "").strip() or SUBSCRIPTION_MODELS.top` 이고 `SUBSCRIPTION_MODELS.top == "claude-sonnet-5"` 다(`providers.py`). 즉 기본은 네 역할 전부 sonnet 이다. 코드가 아니라 문서가 틀렸다(docs/05 §7.1 과 테스트 `test_subscription_path_is_sonnet_for_every_role` 는 sonnet 을 말한다).
2. **[위험 · SUSPECTED] `_Envelope.parse` 는 stdout 끝에 다른 출력이 붙으면 실패한다.** `i = raw.find("{")` 후 `json.loads(raw[i:])` 를 하므로, 봉투 뒤에 경고 줄 한 줄이라도 붙으면 `Extra data` 로 `ProviderError`(exit 3)가 난다. 몇 분 돈 판별을 꼬리 문자열 하나 때문에 버리게 된다. `json.JSONDecoder().raw_decode(raw, i)` 로 첫 객체만 읽으면 닫힌다. CLI 가 실제로 꼬리 출력을 내는지는 확인하지 못했다.
3. **[위험 · SUSPECTED] 보고되는 `model` 이 주 모델이 아닐 수 있다.** `model=models[0] if models else "claude-code"` 는 `modelUsage` 의 **첫 키**를 쓴다. CLI 가 보조 모델(예: 검색·요약용 소형 모델)을 함께 쓰면 그 이름이 먼저 올 수 있고, 그 값이 `CostLedger.models[role]` 과 리포트 비용 표에 그대로 실린다. 요청한 모델(`self.models.model_for(role)`)과 대조하거나 `modelUsage` 전부를 남기는 편이 정확하다.
4. **[개선 · VERIFIED] 재시도 프롬프트의 검색 예산이 갱신되지 않는다.** `base` 는 루프 밖에서 한 번 만들어지고, 그 안의 `self.budget.remaining(request.role)` 은 첫 시도 전 값이다. 첫 시도에서 검색을 쓴 뒤 재시도해도 프롬프트는 같은 예산을 다시 알린다. 예산 초과는 경고로 남으므로 은폐는 아니지만, 재시도가 예산을 두 배로 쓰는 경로가 열려 있다.
5. **[개선 · VERIFIED] 녹화 파일의 `usage` 와 `notional_usd` 범위가 다르다.** `_record(request.role, obj, env, total)` 은 `usage` 에 재시도까지 합친 `total` 을, `notional_usd` 에는 마지막 시도의 `env.notional_usd` 만 쓴다. 같은 파일의 두 필드가 다른 범위를 센다.
6. **[위험 · SUSPECTED] 한 인스턴스를 세 스레드가 공유한다.** `pipeline.run_roles` 가 supply·catalyst·bear 를 `ThreadPoolExecutor(max_workers=3)` 로 동시에 부르는데 `make_provider` 는 테마당 인스턴스 하나를 준다. `self.notional_usd += env.notional_usd` 와 `_work_dir` 의 `if self._own_dir is None:` 확인-후-설정은 잠금이 없다. 결과는 명목 비용 합의 드문 유실이나 빈 임시 디렉터리 여분 정도다. 판정에는 영향이 없다.
7. **[좋은 점 · VERIFIED] 키 제거와 작업 디렉터리 설계가 사고 기록에 맞춰져 있다.** `_child_env` 는 기본으로 두 키를 `pop` 하고, `_work_dir` 은 파이널라이저 없이 `mkdtemp` + `atexit` 로 정리 경쟁을 없앴다. 디렉터리가 사라지면 다시 만든다. 두 사고(2026-08-25 과금, 2026-08-29 `FileNotFoundError`)가 각각 회귀 테스트로 묶여 있다.
8. **[좋은 점 · VERIFIED] `--no-session-persistence` 로 세션 기록 누적을 막는다.** 주석이 실측(16개 · 8MB)을 남겼고 `test_argv_does_not_persist_sessions` 가 지킨다.

## 테스트

- `tests/test_l3_claude_code.py`(26개): 키 제거·명시 유지, 실행 파일 없음, argv(도구 허용·금지·세션 비저장), 스키마·날짜 규칙 프롬프트, 저장소 밖 실행, 필수 키 누락 재시도·포기, 오류 봉투·절단·시간 초과, 검색 초과 경고, 명목 비용 분리, 녹화, 별칭, 구독 sonnet·환경변수 우선, 크레딧 haiku 강제, 병렬 거부, 작업 디렉터리 생존·재생성·인스턴스별 분리.
- `tests/test_l3_pipeline.py`·`tests/test_l4_analyst.py` 는 `make_provider` 경유로 간접 사용한다.
- **빈틈**: 봉투 뒤 꼬리 출력(관찰 2), `modelUsage` 다중 키(관찰 3), 재시도 시 예산 문구(관찰 4)를 재는 테스트가 없다.
