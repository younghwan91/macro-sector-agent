# 29 · 환경변수 한 곳과 JSON 산출물의 타입 — `msa.settings` · `msa.io_schemas`

> **지위: 설계 결정 기록이다.** 판단 상수(가중치·임계값)의 값은 하나도 바꾸지 않는다(`CLAUDE.md` §1).
> 바뀌는 것은 환경변수 **이름**이 사는 곳과, 기계가 다시 읽는 JSON 두 종류의 타입 선언뿐이다.
> 산출물의 바이트(키·순서·값)와 공개 함수의 동작은 그대로다.

작성 2026-12-07.

## 1. 문제

저장소가 읽는 환경변수는 11개다(`ARCHITECTURE.md` §6). 그 이름이 문자열 리터럴로 여러 파일에 흩어져 있었다.

| 이름 | 리터럴이 있던 곳 |
|---|---|
| `MSA_DUCKDB` · `MSA_STATE` · `MSA_SHARADAR_RAW` | `config.paths()` · `demo._pointed_at` · `l4/backtest.py` 워커 |
| `FRED_API_KEY` | `config.fred_api_key()` · `doctor._check_fred` · `demo._ENV_KEYS` |
| `ANTHROPIC_API_KEY` · `ANTHROPIC_AUTH_TOKEN` | `cli research` 경고 · `doctor._check_llm` · `l3/claude_code._child_env` |
| `MSA_L3_MODEL_TOP` · `MSA_L3_MODEL_STANDARD` | `l3/providers.ModelConfig.from_env` · `l3/claude_code.ClaudeCodeProvider.__init__` |
| `MSA_TELEGRAM_TOKEN` · `MSA_TELEGRAM_CHAT_ID` | `vendor/telegram.py` (`ENV_TOKEN` · `ENV_CHAT_ID`) |
| `MSA_SEC_USER_AGENT` | `data/edgar.py` (`SEC_UA_ENV`) |

같은 이름이 두세 곳에 적혀 있으면 하나를 고칠 때 나머지가 조용히 옛 이름을 읽는다 — 예외도 경고도 없다
(`CLAUDE.md` §2 의 "조용한" 실패와 같은 모양이다). 읽는 규칙도 곳마다 조금씩 달라 보였다: `.strip()` 후
빈 값을 없음으로 보는 곳, 기본값을 `get` 의 둘째 인자로 주고 다시 `or` 로 덮는 곳, 공백을 걷지 않는 곳.

JSON 산출물도 같은 문제가 있다. `<cadence>-run.json` 과 `alerts.json` 은 다른 실행(`msa run daily` 의
diff, 사람의 `jq`)이 다시 읽는데, 모양이 `dict[str, Any]` 로만 선언돼 있어 키 오타·빠진 키를 mypy 가
잡지 못했다.

## 2. 결정

1. **새 모듈 `src/msa/settings.py`** 가 이름 상수 전부(`ENV_*`)와 그 목록 `ENV_NAMES` 를 갖는다.
   `ENV_NAMES` 는 `ARCHITECTURE.md` §6 표와 같은 집합이다 — `tests/test_settings.py` 가 두 쪽을 맞춰 본다.
2. **`msa.config` 는 그대로 가장 아래 계층이다.** 경로 세 개와 `FRED_API_KEY` 의 이름(`ENV_DUCKDB` ·
   `ENV_STATE` · `ENV_SHARADAR_RAW` · `ENV_FRED_API_KEY`)과 읽기 도우미 `env_value` 는 `config` 에 정의하고
   `settings` 가 다시 내보낸다. 방향은 `settings → config → errors` 하나뿐이다 — `config` 는 `settings` 를
   임포트하지 않는다. `vendor/telegram.py` 가 `settings` 를 임포트해도 순환이 생기지 않는다(`settings` 는
   `config` 말고 `msa` 를 임포트하지 않는다).
3. **`Settings` (frozen dataclass) 와 `load_settings(environ=None)`.** 한 시점의 환경 스냅샷이다.

   | 필드 | 타입 | 환경변수 |
   |---|---|---|
   | `paths` | `msa.config.Paths` | `MSA_DUCKDB` · `MSA_STATE` · `MSA_SHARADAR_RAW` |
   | `fred_api_key` | `str \| None` (repr 숨김) | `FRED_API_KEY` |
   | `anthropic_key_present` | `bool` | `ANTHROPIC_API_KEY` · `ANTHROPIC_AUTH_TOKEN` |
   | `l3_model_top` · `l3_model_standard` | `str \| None` | `MSA_L3_MODEL_TOP` · `MSA_L3_MODEL_STANDARD` |
   | `telegram_token` | `str \| None` (repr 숨김) | `MSA_TELEGRAM_TOKEN` |
   | `telegram_chat_id` | `str \| None` | `MSA_TELEGRAM_CHAT_ID` |
   | `sec_user_agent` | `str \| None` (repr 숨김) | `MSA_SEC_USER_AGENT` |

4. **읽는 곳을 옮긴다 — 공개 API 는 그대로.** `config.paths()` · `config.fred_api_key()` ·
   `vendor.telegram.telegram_config()` · `l3.providers.ModelConfig.from_env()` · `data.edgar.sec_user_agent()` ·
   `doctor._check_llm/_check_fred` · `cli research` 경고 · `l3.claude_code` 는 이제 상수와 `env_value` /
   `anthropic_key_present` 를 쓴다. 옛 이름 `vendor.telegram.ENV_TOKEN` · `ENV_CHAT_ID` 와
   `data.edgar.SEC_UA_ENV` 는 별칭으로 남는다(테스트와 호출자가 임포트한다). `config.paths()` 는 키워드 전용
   인자 `environ` 을 하나 더 받는다 — 인자 없이 부르면 예전과 같다. 환경을 **쓰는** 곳(`demo._pointed_at` ·
   `l4/backtest.py` 워커)도 상수를 쓴다.
5. **다시 흩어지지 않게 검사를 둔다.** `tests/test_settings.py` 가 `src/msa/` 전체를 AST 로 훑어
   `os.environ.get("<ENV_NAMES 의 이름>")` · `.pop(...)` · `os.environ["..."]` 꼴을 찾으면 실패한다.

`scripts/demo.py` 는 저장소 밖에서 단독으로 도는 스크립트라 `MSA_STATE` 리터럴을 그대로 둔다(검사는
`src/msa/` 만 본다). `ops/scheduler.py` 가 cron 파일에 쓰는 `MSA_TELEGRAM_*` · `MSA_REPO` 는 사람이 읽을
텍스트이지 읽는 곳이 아니다.

## 3. 읽기 규칙

- **호출 시점에 읽는다.** `load_settings()` · `paths()` · `env_value()` 는 부를 때마다 `os.environ` 을 새로
  읽는다. 모듈 임포트 시점에 값을 고정하지 않는다 — 테스트는 `monkeypatch.setenv` 로 값을 갈아끼우고,
  `msa demo` 는 실행 중에 `MSA_STATE` 를 덮는다. `Settings` 를 모듈 전역에 캐시하지 않는다.
- **비었거나 공백뿐이면 없음(`None`)이다.** 있으면 앞뒤 공백을 걷는다. 기존 `fred_api_key` ·
  `telegram_config` · `sec_user_agent` · `ModelConfig.from_env` 와 같은 규칙이다.
- **예외 둘은 그대로 둔다.** 경로(`_env_path`)는 공백만 있으면 기본값이지만, 값이 있으면 공백을 걷지 않고
  `Path(raw).expanduser()` 한다(예전과 같다). Anthropic 키 있음/없음은 빈 문자열만 없음으로 본다 — SDK 가 값을
  그대로 읽으므로 `cli research` 경고·`doctor` 의 예전 판정과 같게 둔다.
- `environ` 인자에 매핑을 주면 그 매핑만 본다. 테스트가 프로세스 환경을 건드리지 않고 조합을 볼 수 있다.

## 4. 비밀

`FRED_API_KEY` · 텔레그램 토큰은 비밀이고 SEC User-Agent 는 연락처다(`ARCHITECTURE.md` §6 "비밀" 열).
`Settings` 의 세 필드는 `field(repr=False)` 라 `repr(settings)` · 로그 · 예외 메시지에 값이 나오지 않는다.
Anthropic 키는 값을 들지 않고 `anthropic_key_present: bool` 만 든다 — 저장소는 그 값을 쓰지 않는다(SDK 와
`claude` CLI 가 직접 읽고, `claude_code._child_env` 는 지우기만 한다). 비밀을 파일에서 읽는 로더는 만들지
않는다 — 값은 환경에만 있다.

## 5. JSON 산출물 타입 — `src/msa/io_schemas.py`

**한 번의 dict 리터럴로 만들어지는 산출물만** `TypedDict` 로 적었다. mypy strict 는 `TypedDict` 리터럴의
키 이름·값 타입·빠진 키를 생산 지점에서 검사한다. 만든 뒤 키를 더하는 dict(`d = {...}; d["k"] = v`)는
`TypedDict` 로 선언하면 mypy 가 막으므로 대상이 아니다.

| 타입 | 파일 | 만드는 곳 |
|---|---|---|
| `RunJson` · `RunStepJson` | `state/runs/<asof>/<cadence>-run.json` | `pipeline.run.RunReport.as_dict` |
| `AlertJson` | `state/checks/<date>/alerts.json` 의 원소 | `ops.alerts.Alert.to_json` |

- 두 산출물 모두 모든 키가 늘 있다 — `NotRequired` 키가 없다. 선택 키가 생기면 `typing.NotRequired` 로
  적는다(Python ≥ 3.12).
- `Alert.to_json` 은 `asdict` 후 키를 덮어쓰던 것을 한 리터럴로 바꿨다. `facts` 는 여전히 `asdict` 의
  깊은 복사본을 쓴다(안의 데이터클래스가 dict 가 되는 동작을 지킨다). 키 순서도 그대로다 —
  `tests/test_settings.py` 가 순서를 본다.
- 소비자: 둘 다 `json.dumps` · `write_snapshot(jsons: Mapping[str, Any])` 로만 넘어간다. `TypedDict` 는
  `dict[str, Any]` 에 대입할 수 없지만 `Mapping[str, Any]` 값 자리에는 들어간다.

## 6. 일부러 옮기지 않은 것

- **판단 상수(가중치·임계값·필터)는 옮기지 않는다.** 그 값은 `msa.basis` 등록부의 근거 항목과 짝이고,
  `tests/test_basis.py` 가 등록부 값과 실제 상수 값을 맞춰 본다(`CLAUDE.md` §1, `docs/24`). 상수만 다른 모듈로
  옮기면 등록부의 위치도 함께 옮겨야 하고, 그 이동 자체가 이 PR 의 목적(이름 한 곳)과 무관한 위험이다.
  환경변수로 덮게 만들지도 않는다 — 환경변수로 덮을 수 있는 임계값은 기록 없이 바뀌는 탐색의 통로다.
- **운영 상수도 제자리에 둔다.** 근거가 판단이 아니라 운영인 값들이다.

  | 상수 | 위치 | 제자리에 두는 이유 |
  |---|---|---|
  | `STORE_LAG_WARN_DAYS` | `doctor.py` (`cli.py` 가 별칭) | 경고 문구와 같은 파일에 있어야 읽힌다 |
  | `DEFAULT_TIMEOUT_S` | `l3/claude_code.py` | `ClaudeCodeProvider(timeout_s=…)` 인자의 기본값 |
  | `SEC_MIN_INTERVAL_S` | `data/edgar.py` | SEC 의 외부 상한(초당 10건)에서 온다 — 출처 주석과 함께 둔다 |
  | `TELEGRAM_MAX_CHARS` | `pipeline/daily.py` | 텔레그램 메시지 길이 한도 — 다이제스트 자르기 코드 옆에 둔다 |
  | `SEARCH_BUDGET_PER_ROLE` | `l3/providers.py` | `docs/05` §5 의 역할별 검색 예산 — 예산 집행 코드 옆에 둔다 |

  이들은 환경에서 오지 않으므로 `Settings` 에 넣을 이유가 없고, 한 모듈로 모으면 값과 그 이유(주석·문구)가
  떨어진다. 환경변수로 덮을 필요가 생기면 그때 `settings` 에 이름을 더하고 이 표에서 옮긴다.

### 후속

- **일간 다이제스트(`state/daily/<asof>/digest.json`)** 는 아직 `dict[str, Any]` 다. `run_daily` 가 리터럴로
  만든 뒤 `digest["judged"]` · `digest["evidence_audit"]` 를 더하고, 렌더러 10여 개가 `dict[str, Any]` 로
  받는다. 타입을 주려면 생산을 한 리터럴로 모으고 렌더러 시그니처를 `Mapping[str, object]` 나 `TypedDict` 로
  바꿔야 한다 — 따로 한다.
- `state/checks/last_run.json`, `portfolio_inputs` 묶음, thesis YAML 은 각자의 스키마 검증
  (`l3/schema.py` 등)이 있거나 점진적으로 만들어지는 dict 라 이번 범위 밖이다.
