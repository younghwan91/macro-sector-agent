# src/msa/l35/analyst.py

L3.5 수급 균형 조사(`docs/26`)의 **수급 애널리스트** 역할이다. 시스템 프롬프트·요청 조립·1회 실행·사람용 보고서·`--dry-run` 용 합성
응답을 둔다. 스키마와 검증은 `l35/balance.py` 에 있고 이 모듈은 그것을 import 한다. L3 의 provider 추상(`msa.l3.providers`)과 mock
등록(`msa.l3.roles`)을 그대로 쓴다. L3 `supply_analyst` 와 같은 재료(생산능력·리드타임·원가곡선)를 보지만, 5축 판별의 입력이 아니라
"향후 3~5년 격차가 벌어지는가" 라는 독립 논지를 묻는다(모듈 docstring 표). CLI `msa balance` 만 호출한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `REQUIRED_PROHIBITIONS` | `("가격을 말하지 마라", "종목을 말하지 마라")` | `tuple` | — | 테스트(`test_l35_balance.py::test_prompt_forbids_price_and_stocks`) |
| `SYSTEM` | 역할 프롬프트(절대 규칙 1~9, 6-1 포함) | `str` | — | 내부, 테스트 |
| `build_request(theme, asof, *, unit_hint="", thesis=None)` | 테마 하나의 요청(`role="balance_analyst"`, `json_schema=balance.SCHEMA`) | `CompletionRequest` | — | 내부, 테스트 |
| `run(provider, theme, asof, *, unit_hint="", thesis=None)` | 1회 호출 → 문서 모양(검증 없음) | `dict` | 제공자 오류(`ProviderError` 등), JSON 파싱 오류 | `cli.py`(`balance`), 테스트 |
| `render_report(doc)` | 사람용 Markdown | `str` | `TypeError`(문자열 `cagr_pct`, 심층 5) | `cli.py`(`<theme>.report.md`), 테스트 |
| `MOCK_OUTPUT` | 합성 응답(`synthetic: True`, `balanced`) | `dict` | — | 모듈 로드 시 `_roles.register_mock_output("balance_analyst", …)`, 테스트 |
| `schema_json()` | 스키마 JSON 문자열 | `str` | — | 디버깅용(호출자 없음) |

## 데이터 흐름

- 입력:
  - `theme`, `asof`(CLI 의 `--asof` 또는 오늘), `unit_hint`(CLI `--unit`).
  - `thesis`: CLI 가 `find_thesis(theme, today, p.theses)` 로 찾은 L3 논지 YAML. `state/theses/` 에 있고 gitignore 된 본 체크아웃 전용이다.
  - `LLMProvider`: 기본 `claude_code`, `--dry-run` 이면 `mock`.
- 변환:
  - `_thesis_block` 이 L3 논지에서 세 가지를 잘라 싣는다. `claim` 은 앞 600자, `axes` 중 `unit_demand`·`capital_cycle`·`cost_curve` 의 `referee_ruling` 은 각 300자, `invalidations` 는 앞 3개를 각 120자까지 싣는다.
  - `build_request` 가 `SYSTEM` 과 대상·기존 논지·조사 3단계 지시를 한 요청으로 묶는다.
  - `provider.complete(...).json()` 의 결과에 `{"theme", "asof", **obj}` 를 붙이고 `theme`·`asof` 를 코드 값으로 다시 덮는다.
- 출력: 수급 문서 dict. 검증·저장은 호출자(`cli.py` 가 `_bal.validate` → `_bal.write`)가 한다. `render_report` 는 그 문서를
  `<theme>.report.md` 로 만든다.
- PIT: 백테스트 경로가 없다. 기존 논지는 CLI 가 `today` 이하 기준으로 찾는다. 증거 날짜가 `asof` 이후인지는 이 모듈도
  `balance.validate` 도 보지 않는다(`balance.py` 리뷰 심층 3).

## 불변식·규칙

- **§4**: 종목을 말하지 않는다. 실제 보증은 `balance.SCHEMA` 에 종목·가격 칸이 없는 것이다(`additionalProperties: False`).
  `REQUIRED_PROHIBITIONS` 는 프롬프트에 금지문이 **있는지**를 검사하는 존재 검사다(이유는 `msa.l2.analyst.REQUIRED_PROHIBITIONS` 주석).
- **§3**: 프롬프트 규칙 7 "출처 없는 주장은 저장되지 않는다" 를 적었지만 집행은 `balance.validate` 가 하고, 집행 범위가 프롬프트보다
  좁다(심층 1).
- **§5**: `invalidations` 는 스키마 `minItems: 1` 과 `balance.validate` 가 요구한다.
- **§7·§8**: 규칙 1 "가격을 말하지 마라". 보고서 끝에 "이 문서는 논지이지 명단이 아니다 … 트리아지 점수에 들어가지 않는다" 를
  찍는다.

## 심층 리뷰

1. **위험 · VERIFIED** — 프롬프트와 검증기가 같은 계약을 다르게 말한다.
   - 규칙 5 "**`what_would_close_it` 을 반드시 채워라.**" 와 달리 `balance.validate` 는 `tightening` 일 때만 요구한다.
   - 규칙 7 "모든 driver·rigidity 가 `evidence_ids` 로 실재하는 근거를 가리켜야 한다" 와 달리, `validate` 는 빈 `evidence_ids` 를
     통과시킨다(`balance.py` 리뷰 심층 2).

   모델은 프롬프트를 따르려 하지만, 어기더라도 저장된다. 첫 번째는 계약이 느슨한 쪽이 의도일 수 있다(스키마 description 이
   "`tightening` 이면 필수"). 두 번째는 §3 집행 공백이다.
2. **개선 · VERIFIED** — 규칙 3 은 "실물 단위 시계열이 없으면 `unit` 을 비우고 그렇다고 말해라 — 이 조사를 안 하는 것이 맞는
   답일 수 있다" 고 정답 경로를 열어 둔다. 그런데 그 답은 `balance.validate` 의 "unit 이 비었다" 거부로 이어진다. CLI 는 이를
   `except Exception` 으로 받아 `실패 — BalanceRejected: …` 로 찍고 `fails += 1` 로 센다. 이 거부 자체는 `docs/26` §6.2 와 맞다.
   다만 모델이 올바르게 "이 테마는 조사 대상이 아니다" 라고 답한 경우와, 스키마 위반·제공자 오류를 출력과 실패 수에서 구분하지
   않는다. 회전(`rotation`)도 그 테마를 계속 "조사 없음" 으로 맨 앞에 고르므로, 같은 테마가 매번 같은 거부로 돌아온다.
3. **개선 · VERIFIED** — `_thesis_block` 은 `str(thesis.get('claim') or '')[:600]`·`[:300]`·`[:3]`·`[:120]` 으로 기존 논지를 자르지만
   잘렸다는 표시(`…`, "외 N건")를 붙이지 않는다. 프롬프트 맥락이라 §2 의 데이터 절단과 같은 무게는 아니다. 다만 무효화 조건이
   4개 이상인 논지에서 모델은 나머지가 없다고 읽는다. "같은 검색을 반복하지 마라" 는 지시와 함께 주므로, 잘린 부분이 무엇이었는지
   모델이 알 길이 없다.
4. **개선 · VERIFIED** — `run` 의 `if obj.get("synthetic"): out["synthetic"] = True` 는 바로 위 `{"theme": theme, "asof": asof, **obj}`
   가 이미 `synthetic` 을 옮겼으므로 중복이다. 해롭지는 않고, 의도를 드러내는 줄로 읽힌다(`test_run_preserves_the_synthetic_flag`).
   반대로 `synthetic` 을 **지우는** 장치는 없으므로 실제 제공자가 그 키를 돌려주면 실제 조사가 합성으로 표시된다. 스키마의
   `additionalProperties: False` 가 그것을 막는지는 제공자의 스키마 검사 깊이에 달려 있다(SUSPECTED — `claude_code` 는 최상위
   `required` 만 본다는 것이 `l2/regime.py` 리뷰에서 확인됐지만 `additionalProperties` 처리는 확인하지 않았다).
5. **개선 · SUSPECTED(잠재)** — `render_report` 의 `f" (연 {dem['cagr_pct']:+.1f}%p)"` 는 `cagr_pct` 가 문자열이면 `TypeError` 다. 현재
   유일한 호출 경로(CLI)는 `_bal.validate(doc)` 직후에 부르고, `_check_cagr` 가 문자열을 실수로 되써 넣으므로 발생하지 않는다.
   정규화 이전에 저장된 옛 문서로 보고서를 다시 만드는 호출자가 생기면 드러난다.
6. **좋은 점 · VERIFIED** — `run` 이 `out["theme"], out["asof"] = theme, asof` 로 코드 값을 마지막에 덮는다(주석: "모델이 같은 키를
   되돌려줘도 덮어쓰지 못한다"). 파일 경로가 `theme` 에서 나오므로 모델이 다른 테마 파일을 덮는 경로가 막힌다.
7. **좋은 점 · VERIFIED** — 기존 L3 논지를 입력으로 넣어 "같은 검색을 두 번 하지 않게" 한다(`docs/26` §4). 논지가 없으면 그 사실을
   명시한다("아직 `msa research` 를 거치지 않았다"). `render_report` 는 `who_captures_it` 가 없으면 "(미기재)", `what_would_close_it` 이
   없으면 "(없음)" 으로 빈칸을 숨기지 않고 보여 준다. 합성 응답은 `magnitude`·`ratio_note`·`claim`·URL(`example.invalid`)에 합성이라고 적는다.

## 테스트

- `tests/test_l35_balance.py`:
  - `test_prompt_forbids_price_and_stocks`, `test_prompt_lists_all_five_rigidity_kinds`, `test_prompt_carries_the_prior_thesis_to_avoid_double_search`,
    `test_prompt_warns_about_industry_shrinkage`.
  - `test_mock_output_is_labelled_and_valid`, `test_run_preserves_the_synthetic_flag`.
  - `test_report_says_it_is_a_thesis_not_a_list`, `test_report_asks_who_captures_the_gap`.
- 공백:
  - `_thesis_block` 의 절단 경계(긴 claim, 무효화 4개 이상).
  - 모델이 `theme`·`asof` 를 다른 값으로 돌려줄 때 덮어쓰기.
  - `unit` 을 비운 정답 응답이 CLI 에서 실패로 세어지는 경로.
  - 문자열 `cagr_pct` 의 `render_report`.

  위 경우는 테스트가 없다.
