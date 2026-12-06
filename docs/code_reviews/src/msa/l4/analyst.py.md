# src/msa/l4/analyst.py

설계 §9.2 의 P3 종목 분석가다. 코드가 고른 종목(구획 I-A 트리아지 상위 N)에 대해 LLM 에게 **"이 회사의 재무가 무너지고 있는가"** 하나만 묻고, 증거·무효화 조건이 붙은 노트를 `state/stock_notes/<TICKER>.yaml` 에 저장한다.
노트는 `NOTE_TRUST` 로 `J_ticker` 성분이 되어 트리아지 J 축에 섞인다(`J = 0.5·J_theme + 0.5·J_ticker`, `msa.triage.blend_ticker_trust`). L4 의 결정론 선정(하드 제외 통과 전부)과는 무관한, 트리아지 쪽 부가 계층이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `NoteRejected` | `Rejected, ValueError` 하위 클래스 | — | — | `validate`, `cli.py` |
| `Candidate` | frozen dataclass(`ticker, theme, triage`) | — | — | `cli.py`, 테스트 |
| `candidates` | `(triage_rows, *, partition, top_n)` | `list[Candidate]` (triage 내림차순 → ticker 오름차순) | `KeyError`(`ticker` 없음) | `cli.py::stock_notes`, `tests/test_l4_analyst.py` |
| `build_request` | `(cand, pick, asof)` | `CompletionRequest`(role `stock_analyst`, `SYSTEM`, `SCHEMA`) | — | `run`, 테스트 |
| `validate` | `(note)` | `None` | `NoteRejected` | `write`, `cli.py`, 테스트 |
| `path_for` | `(root, ticker)` | `Path` | — | `write`, `read` |
| `write` | `(root, note)` | 저장 경로 | `NoteRejected` | `cli.py`, 테스트 |
| `read` | `(root, ticker)` | `dict \| None` | `yaml.YAMLError` | `cli.py`, `load_all`, `skipped_synthetic`, 테스트 |
| `load_all` | `(root, tickers)` | `ticker → NOTE_TRUST` (노트 없음·합성은 키 없음) | `yaml.YAMLError` | `pipeline/daily.py::_stock_notes_block`, 테스트 |
| `skipped_synthetic` | `(root, tickers)` | 합성 노트 ticker 목록 | — | `pipeline/daily.py`, `tests/test_hedge_fund_invariants.py` |
| `run` | `(provider, cand, pick, asof)` | 노트 모양 dict(검증 전) | 제공자 예외 | `cli.py` |
| `summarize` | `(notes)` | 한 줄 요약 | — | `cli.py`, 테스트 |
| `declared_constants` | `()` | dict | — | `triage.py`(간접), 테스트 |
| 상수 | `VERDICTS`, `NOTE_TRUST`(1.00/0.60/0.20), `SYSTEM`, `SCHEMA`, `REQUIRED_PROHIBITIONS`, `CONTEXT_COLUMNS`, `MOCK_OUTPUT` | — | — | `triage.py`(`NOTE_TRUST`), `basis.py`(근거 등록), 테스트 |

import 시점에 `_roles.register_mock_output("stock_analyst", MOCK_OUTPUT)` 를 호출하는 부작용이 있다.

## 데이터 흐름

- 입력:
  - 최신 `state/daily/<날짜>/digest.json` 의 `triage.rows`(후보 선정)와 `themes[].picks[]`(재무 맥락) — `cli.py::stock_notes` 가 읽어 넘긴다.
  - `CONTEXT_COLUMNS` 8개(`price, mcap, adv20_usd, net_debt_ebitda, cash_runway_q, from_52w_high, red_flags, survival_unjudged`). 사람이 리포트에서 보는 것과 같은 숫자다.
  - LLM 제공자(기본 `claude_code`, `--dry-run` 은 mock).
  - 스토어를 직접 읽지 않는다. 오늘의 경로 전용이고 백테스트 경로는 없다(LLM 은 백테스트 불가, `docs/rules.md` §1).
- 변환:
  1. `candidates`: 구획이 맞고 `triage` 가 None 이 아닌 행을 `(-triage, ticker)` 로 정렬해 앞 N 개. 이미 노트가 있는 종목은 호출자가 뺀다(`--refresh` 가 아니면).
  2. `build_request`: 대상·코드가 계산한 재무·질문 하나·JSON 스키마.
  3. `run`: 제공자 응답 JSON 을 노트 모양으로 감싼다. `synthetic` 표시를 보존한다.
  4. `validate` → `write`: YAML 로 덮어쓴다.
  5. `load_all`: 다음 `msa run daily` 에서 노트를 `NOTE_TRUST` 로 바꿔 `digest["stock_notes"]` 에 넣는다. 합성 노트는 건너뛰고 `skipped_synthetic` 이 센다.
- 출력: `state/stock_notes/<TICKER>.yaml`(gitignore 대상), 그리고 트리아지 J 의 종목 성분.

## 불변식·규칙

- **§4**: 후보는 `candidates` 가 고른다. LLM 은 명단을 받기만 하고 `SYSTEM` 이 "너는 이 종목을 고르지 않았다" 를 명시한다. `REQUIRED_PROHIBITIONS` 가 금지문의 존재를 테스트 가능한 형태로 고정한다.
- **§3**: `validate` 가 빈 `evidence` 와 URL 이 아닌 `source_url`, 빈 `claim` 을 거부한다. `SCHEMA` 도 `evidence.minItems = 1`.
- **§5**: 빈 `invalidations` 를 거부한다.
- **§7·§8**: 스키마에 목표가·투자의견·기대수익 칸이 없다. `SYSTEM` 규칙 1 이 금지한다.
- **§2**: 노트 없음은 0 이 아니라 키 부재(`load_all`) → `J = J_theme`(특수해). 합성 노트를 점수에서 빼되 세어 보고한다.
- **§1**: `NOTE_TRUST` 는 근거 없는 선언값이며 `msa.basis` 에 `NoBasis` 로 등록돼 있다고 주석이 밝힌다.

## 심층 리뷰

1. **버그 의심 · VERIFIED — "모름" 을 표현할 판정값이 없다.**
   주석은 "`bear` 의 종목판이라 부정 쪽이 기본이다 — 모르면 `unknown` 이지 `intact` 가 아니다" 라고 쓰고, `SYSTEM` 규칙 5 는 "모르면 `strained` 가 아니라 근거를 못 찾았다고 적어라" 라고 한다. 그런데 `VERDICTS = ("intact", "strained", "breaking")` 이고 `SCHEMA` 의 `verdict` enum 도 이 셋뿐이며 `validate` 는 다른 값을 거부한다. 근거를 못 찾은 모델은 셋 중 하나를 고르거나(규칙 5 위반을 강요받는다) 스키마 거부로 실패할 수밖에 없다. 억지로 고른 판정이 저장되면 `NOTE_TRUST` 를 통해 J 를 움직인다. 고치려면 판정값 추가가 필요하고, 그것은 `NOTE_TRUST` 의 새 선언을 동반하므로 이 리뷰는 방향만 적는다.
2. **위험 · VERIFIED — `validate` 가 증거의 `date` 를 검사하지 않는다.**
   `SCHEMA` 는 `"required": ["claim", "source_url", "date"]` 로 날짜를 요구하지만, `validate` 는 `source_url` 과 `claim` 만 본다. 제공자가 스키마를 강제하지 않는 경로(예: 로컬 CLI 응답)에서 날짜 없는 증거가 저장될 수 있다. `CLAUDE.md` §3 의 증거 형식 `{claim, source_url, date, reliability}` 중 날짜는 무효화 조건의 시점 판단 재료다. `reliability` 도 검사하지 않는다.
3. **위험 · VERIFIED — 재분석이 이전 노트를 덮어쓰고, docstring 이 말하는 이력은 어디에도 남지 않는다.**
   `write` docstring 은 "이력은 `journal/` 이 진다" 고 하지만, `cli.py::stock_notes` 와 이 모듈 어디에도 저널 항목을 만드는 코드가 없다. `state/stock_notes/` 는 `.gitignore` 대상이다. `--refresh` 로 다시 부르면 이전 판정·증거·무효화 조건이 사라진다. 트리아지 J 를 움직인 근거를 사후에 재구성할 수 없다는 점에서 `CLAUDE.md` §6 의 취지(검증 가능한 기록)와 거리가 있다.
4. **개선 · VERIFIED — `path_for` 가 ticker 를 그대로 파일명에 쓴다.**
   `Path(root) / f"{ticker}.yaml"` 은 `/` 가 들어간 ticker 에서 하위 디렉터리를 만들거나 실패한다. Sharadar ticker 는 `.` 을 쓰므로(`BRK.B`) 현재 피해는 없다. 입력이 코드가 고른 ticker 라 보안 문제는 아니다.
5. **좋은 점 · VERIFIED** — 합성 응답 방어가 두 겹이다. `run` 이 `synthetic` 표시를 보존하고, `load_all` 이 합성 노트를 점수에서 뺀 뒤 `skipped_synthetic` 이 그 수를 보고한다. `MOCK_OUTPUT` 의 `mechanism` 문구 자체에도 합성이라고 적혀 있다.
6. **좋은 점 · VERIFIED** — `candidates` 는 `top_n` 이 음수면 0 으로 자르고, `triage` 가 None 인 행(계산 불가)을 후보에서 뺀다. 정렬 타이브레이커가 ticker 라 결정론이다.

PIT·NaN 랭킹·0 나눗셈과 관련된 계산은 없다. `CONTEXT_COLUMNS` 의 값이 NaN 이면 `pick.get(c) is not None` 검사를 통과해 프롬프트에 `nan` 으로 실릴 수 있으나, 다이제스트 행은 이미 NaN 을 None 으로 바꾼 상태라(`pipeline/daily.py` 의 정규화) 실제로는 걸리지 않는다.

## 테스트

- `tests/test_l4_analyst.py` (20개): 코드가 후보를 고름, 계산 불가 triage 제외, `top_n=0`, 스키마에 추천 칸 없음, 금지문과 단일 질문, 사람과 같은 숫자, 증거·무효화 필수, 미지의 verdict 거부, 왕복, 노트 없는 종목 키 부재, J 특수해·블렌드, 노트가 구획을 못 옮김, C·R 불변, 선언값, mock 표시·등록, 일간 블록.
- `tests/test_hedge_fund_invariants.py`: `test_stock_note_touches_j_only_and_only_that_ticker`, `test_absent_note_is_the_identity_not_a_penalty`, `test_synthetic_stock_notes_never_reach_the_score`, `test_llm_layers_cannot_emit_a_recommendation`, `test_mock_outputs_are_all_marked_synthetic`.
- 공백:
  - `date` 가 빠진 증거를 `validate` 가 통과시키는 경로의 테스트가 없다(심층 리뷰 2).
  - "근거를 못 찾음" 을 어떻게 저장하는지에 대한 테스트가 없다 — 지금은 표현할 수 없다(심층 리뷰 1).
