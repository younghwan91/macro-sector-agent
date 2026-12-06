# src/msa/l3/evidence_triage.py

`evidence_audit` 이 `partial`(원문에서 숫자를 못 찾음)로 남긴 증거만 LLM 에게 넘겨 "사람이 먼저 열 것" 순서를 매기게 하는 모듈이다. 판정은 `open_first`·`likely_rounding`·`minor` 셋뿐이고, 에이전트가 실패하면 못 찾은 비율로 정렬한 결정론 순서로 내려가며 그 사실을 사유 문자열로 돌려준다.
실사 뒤의 운영 계층이다. `msa ops audit-evidence` 와 `msa run daily` 의 실사 단계(`pipeline/daily.py`)가 부르고, 결과는 다이제스트의 `evidence_audit[theme].triage` 로 간다. 게이트·확신도·편입 여부는 만지지 않는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `OPEN_FIRST`·`LIKELY_ROUNDING`·`MINOR`·`VERDICTS` | 판정 문자열 | 상수 | — | 내부, 테스트 |
| `Triage` | frozen `(evidence_id, verdict, why, look_for, axes=(), fallback=False)` + `first` | — | — | `pipeline/daily.py`, `cli.py` |
| `TRIAGE_SCHEMA` | 출력 JSON Schema (`additionalProperties: false` 전 계층) | 상수 | — | `run_triage`, `_run_triage_api`, 테스트 |
| `deterministic_order` | `(checks, axis_refs)` | `tuple[Triage]` | — | `run_triage`, 테스트 |
| `triage_prompt` | `(theme, checks, evidence, axis_refs)` | `(system, user) \| None` | — | `run_triage`, 테스트 |
| `parse_triage` | `(payload, axis_refs)` | `tuple[Triage]` | — | `run_triage`, 테스트 |
| `render_triage` | `(items, *, total_partial, urls=None)` | `list[str]` | — | `cli.py`, `pipeline/daily.py`, `tests/test_pipeline_daily.py` |
| `TRIAGE_MODEL`·`TRIAGE_MAX_TOKENS`·`TRIAGE_ROLE`·`TRIAGE_PROVIDER` | `"claude-haiku-4-5"`·`4000`·`"triage"`·`"claude_code"` | 상수 | — | `run_triage` |
| `run_triage` | `(theme, checks, evidence, axis_refs, *, provider="claude_code", model=TRIAGE_MODEL)` | `(tuple[Triage], 사유 str)` | 삼킨다(폴백) | `cli.py`(`ops audit-evidence`), `pipeline/daily.py` |

## 데이터 흐름

**입력**: `EvidenceCheck` 목록(`evidence_audit`), thesis 의 `evidence[]`, 축→증거 id 매핑(`AuditResult.axis_refs`), 제공자 이름 또는 객체.

**변환**
1. `triage_prompt` 가 `status == PARTIAL` 인 것만 골라 행(evidence_id · claim 600자 · url · 검사한 숫자 · 못 찾은 숫자 · 이 증거가 받치는 축)을 만든다. `verified`·`unreachable`·`unsupported` 는 넣지 않는다. 행이 없으면 `None` → `((), "")`.
2. 제공자 호출:
   - 기본(`claude_code` 등): `make_provider(provider, theme_id=theme)` → `CompletionRequest(role="triage", json_schema=TRIAGE_SCHEMA, max_tokens=4000, allow_search=False)` → `complete().json()`.
   - `provider == "anthropic"`: `_run_triage_api` 가 SDK 를 직접 부른다. `model` 이 `API_CREDIT_ALLOWED_MODELS` 밖이면 호출하지 않고 폴백한다.
3. `parse_triage` 가 항목을 읽는다. 모르는 판정은 버리고, `axes` 는 에이전트 값이 아니라 코드의 `axis_refs` 로 채운다. 같은 id 에 다른 판정이 오면 무거운 쪽(`open_first` > `minor` > `likely_rounding`)을 남기고 `why` 에 흔들림을 적는다.
4. 예외·빈 목록이면 `deterministic_order`: 못 찾은 비율 내림차순, 비율 ≥ 0.5 면 `open_first`, 아니면 `minor`, `fallback=True`.

**출력**: `(items, 사유)`. 사유는 성공이면 `""`, 폴백이면 예외 형식·메시지. 파일을 쓰지 않는다. `render_triage` 는 "먼저 열 것" 만 이름으로, 나머지는 수로 적는다.

**오류 경로**: 모든 예외를 `except Exception` 으로 잡아 폴백한다(다이제스트를 죽이지 않기 위해). 종료 코드에 관여하지 않는다.

## 불변식·규칙

- **§3 보강의 역할 분리**: "숫자가 원문에 있나" 는 코드(`evidence_audit`), "어느 것을 먼저 열까" 는 LLM, 최종 판정은 사람이다. 에이전트는 `verified` 를 볼 수 없고, 축 매핑을 지어낼 수 없다.
- **§2**: 폴백이면 사유를 돌려주고 `render_triage` 가 "(기계 순서 — 에이전트 실패)" 를 붙인다. 판정 충돌은 `why` 에 적는다.
- **크레딧 정책**: `anthropic` 경로는 haiku 만 허용하고, 다른 모델이면 호출하지 않는다(조용히 낮추지 않는다).
- **§1**: `deterministic_order` 의 `r >= 0.5` 는 폴백 정렬의 표시 구분이다. 판정에 영향이 없다. 다만 이 값의 근거는 코드에 적혀 있지 않다(관찰 4).

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 에이전트가 빠뜨린 항목이 조용히 사라진다.** `parse_triage` 는 에이전트가 낸 항목만 돌려준다. 입력 7건 중 5건만 답하면 나머지 2건은 결과에 없고, `run_triage` 는 `if not items:`(전부 빠진 경우)만 폴백한다. `render_triage` 의 "나머지 N건" 도 `rest = len(items) - len(first)` 라 빠진 건을 세지 않는다. 프롬프트가 "모든 항목에 대해 정확히 한 번씩" 을 요구하지만 검사하지 않는다. 빠진 id 를 `deterministic_order` 로 채우거나 수를 적어야 §2 에 맞다.
2. **[버그 의심 · VERIFIED] 에이전트가 입력에 없는 id 를 내도 받아들인다.** `parse_triage` 는 `eid` 를 입력 행 집합과 대조하지 않는다. 지어낸 id 나 `verified` 증거의 id 가 `open_first` 로 오면 "먼저 열 것" 에 실린다(축은 코드가 채우므로 `axis_refs` 에 있는 id 면 축 표시까지 붙는다). docstring 의 "`verified` 건을 건드릴 수 없다 — 입력에 넣지 않는다" 는 입력만 막고 출력은 막지 않는다. `triage_prompt` 가 만든 id 집합으로 걸러야 한다.
3. **[위험 · VERIFIED] `claude_code` 경로에서는 `TRIAGE_SCHEMA` 의 `maxLength`·`enum` 이 강제되지 않는다.** `ClaudeCodeProvider` 는 최상위 `required`(`items`)만 확인한다. 판정 enum 은 `parse_triage` 가 거르지만 `why`·`look_for` 200자 제한은 아무도 보지 않는다. 리포트 줄 길이 외에는 해가 없다.
4. **[개선 · VERIFIED] 폴백의 0.5 구분에 근거 표기가 없다.** `verdict=OPEN_FIRST if r >= 0.5 else MINOR` 는 이 저장소 규약상 선언값이다. 판정을 바꾸지 않는 표시 구분이므로 값 자체를 문제 삼을 이유는 없다. `basis` 레지스트리나 주석에 "근거 없음 — 폴백 정렬 표시용" 을 적어 두면 §1 의 "없으면 없다고 적는다" 가 채워진다.
5. **[개선 · VERIFIED] `model` 인자가 구독 경로에서 무시된다.** docstring 이 밝히듯 `claude_code` 는 `ClaudeCodeProvider` 기본 배치(역할 `triage` → standard = sonnet, effort medium)를 쓴다. `TRIAGE_MODEL = "claude-haiku-4-5"` 와 주석의 "$0.0083 실측" 은 크레딧 경로 이야기라, 기본 경로를 읽는 사람이 haiku 로 돈다고 오해하기 쉽다.
6. **[개선 · VERIFIED] `_run_triage_api` 가 `AnthropicProvider` 를 다시 구현한다.** 모델 검사·`output_config`·텍스트 이어붙이기가 `providers.AnthropicProvider` 와 중복이고, `stop_reason` 이 `refusal`·`max_tokens` 인 경우를 따로 보지 않는다(JSON 파싱 실패로 폴백되므로 은폐는 아니다). `make_provider("anthropic")` 에 `allow_search=False` 요청을 보내면 경로가 하나로 준다.
7. **[좋은 점 · VERIFIED] 판정 충돌을 기록한다.** 같은 id 에 `minor`·`open_first` 가 같이 오면 무거운 쪽을 남기고 `⚠ 분류가 흔들렸다 (minor↔open_first)` 를 붙인다. 같은 판정 중복은 흔들림으로 치지 않는다. 실측 사례(`[26]`)가 테스트로 묶여 있다.
8. **[좋은 점 · VERIFIED] 축 매핑을 에이전트에게서 빼앗았다.** `axes=ax.get(eid, ())` 로 코드가 덮어쓰므로 에이전트가 "이 증거가 축 3 을 받친다" 를 지어낼 수 없다.

## 테스트

- `tests/test_l3_evidence_triage.py`(17개): verified·못 읽음 입력 제외, 볼 것 없으면 `None`, 축은 코드가, 모르는 판정 버림, 스키마 `additionalProperties`, 폴백 정렬·문구, 허용 외 모델 폴백, 기본 제공자 = 구독 CLI, 공통 요청 계약, 제공자 실패 폴백, 빈 결과 폴백, 리포트 문구·URL 위치, 판정 충돌·중복.
- `tests/test_pipeline_daily.py` 가 `render_triage` 를 다이제스트 경로에서 쓴다.
- **빈틈**: 일부 항목 누락(관찰 1), 입력 밖 id(관찰 2)를 재는 테스트가 없다.
