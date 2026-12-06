# src/msa/l2/analyst.py

P2 매크로 레짐(`docs/25`)의 **매크로 스트래티지스트** 역할이다 — 시스템 프롬프트·출력 스키마·요청 조립·실행·요약·`--dry-run`
용 합성 응답을 둔다. 제거된 L2 DAG 가 아니다(`l2/regime.py` 리뷰 머리말 참조): 어떤 거시 변수를 볼지 코드가 고르지 않고,
분석가가 증거와 함께 가져온 판정 3값을 `regime.write` 가 검증·저장한다. L3 의 provider 추상(`msa.l3.providers`)을 그대로 쓴다.
CLI `msa regime` 과 `pipeline/daily.py::_regime_block` 이 호출한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `CLASS_MEANING` | 8칸 → 한 줄 뜻 | `dict` | — | 내부(프롬프트) |
| `SYSTEM` | 역할 프롬프트(절대 규칙 5개) | `str` | — | 내부, 테스트 |
| `SCHEMA` | JSON 스키마 — 8칸 `required`, 칸마다 `verdict`·`mechanism`·`invalidations`(≥1)·`evidence`(≥1, `claim`·`source_url`·`date` 필수) | `dict` | — | 내부, 테스트 |
| `build_request(week, asof)` | 8칸 한 번에 묻는 요청 | `CompletionRequest` | — | 내부, 테스트 |
| `REQUIRED_PROHIBITIONS` | 프롬프트가 담아야 할 금지문 2개 | `tuple` | — | 테스트(`test_hedge_fund_invariants.py`, `test_l2_regime.py`) |
| `run(provider, *, week, asof)` | 1회 호출 → 문서 모양 | `dict` | 제공자 오류(`ProviderError` 등) | `cli.py`(`regime`), 테스트 |
| `theme_classes(themes)` | 테마 → `cycle_class` | `dict` | — | `pipeline/daily.py`, 테스트 |
| `summarize(doc)` | 리포트 한 줄 | `str` | — | `cli.py`, `pipeline/daily.py`, 테스트 |
| `MOCK_OUTPUT` | 합성 응답(`synthetic: True`) | `dict` | — | 모듈 로드 시 `roles.register_mock_output("macro_strategist", …)` |

## 데이터 흐름

- 입력: `week`(ISO 주), `asof`(기준일), `LLMProvider`(`claude_code`=로컬 `claude` CLI 하위 프로세스, `anthropic`=API 키,
  `mock`·`fixture`=오프라인). 네트워크는 제공자가 한다(웹 검색 포함 여부는 제공자 설정). 파일·DuckDB 접근 없음.
- 변환: `build_request` 가 `SYSTEM` + 8칸 뜻 목록 + 기준일·지평(3~6개월)을 한 요청으로 만든다 → `provider.complete(...).json()`
  → `{"asof", "week", "classes", ["synthetic"]}`. **검증하지 않는다** — 호출자(`regime.validate`/`regime.write`)가 한다.
- 출력: 레짐 문서 dict. 저장은 `regime.write`.
- PIT: 해당 없음. 오늘의 판정이며 백테스트 경로가 없다(`docs/25` §4.1). 프롬프트가 증거에 날짜를 요구하지만 그 날짜가 `asof`
  이전인지는 아무도 검사하지 않는다(L3 는 `--decision-date` 로 미래 증거를 검사한다 — 여기에는 그 장치가 없다).

## 불변식·규칙

- **§4**: 종목을 말하지 않는다 — 실제 보증은 **출력 스키마에 종목을 담을 칸이 없다**는 것이고, 프롬프트 금지문은 보조다
  (`REQUIRED_PROHIBITIONS` 주석이 토큰 부재 검사가 왜 틀렸는지 기록).
- **§3·§5**: 스키마가 `evidence`·`invalidations` 를 `minItems: 1` 로 요구하고, 저장 전 `regime.validate` 가 다시 본다.
- **§7·§8**: 프롬프트 규칙 4 "수익률을 말하지 마라" — 판정은 차트를 여는 순서만 민다.
- **§1·`docs/25` §5**: 거시 변수 목록을 코드에 두지 않는다("어떤 변수를 볼지는 네가 정한다"). 모르면 `neutral` 이 정답이라고
  프롬프트가 명시한다.

## 심층 리뷰

1. **위험 · VERIFIED** — `run` 의 docstring: "검증은 호출자가 한다 — 여기서 삼키면 실패가 조용해진다." 그런데 호출자의 검증
   (`regime.validate`)은 8칸 완비를 보지 않고(`regime.py` 리뷰 심층 1), 이 모듈의 `SCHEMA` 의 `"required": list(CYCLE_CLASSES)` 는
   제공자가 깊게 검사할 때만 효력이 있다. 기본 제공자 `claude_code` 는 최상위 `required`(`classes`)만 본다. 결과적으로 `build_request`
   가 사용자 메시지에 적은 "칸을 빠뜨리면 거부된다" 는 기본 경로에서 **참이 아니다.** `run` 이 `set(obj["classes"]) ==
   set(CYCLE_CLASSES)` 를 확인하거나 `regime.validate` 가 그렇게 하면 된다.
2. **개선 · VERIFIED** — `SYSTEM` 은 `evidence` 에 "URL 과 날짜를 단다" 고 요구하고 `SCHEMA` 도 `date` 를 필수로 두지만, 날짜가
   `asof` 이전인지(미래 문서), 날짜 형식인지 검사하는 곳이 없다. L3 는 같은 문제를 `--decision-date` 로 다룬다. 레짐은 매주 저장돼
   다음 주까지 R 계수를 바꾸므로 같은 강도의 검사가 필요하다.
3. **좋은 점 · VERIFIED** — `build_request` 는 `CLASS_MEANING` 을 순회해 프롬프트를 만들고 `SCHEMA` 는 `CYCLE_CLASSES` 로
   만든다. 두 출처가 어긋날 수 있지만 `tests/test_l2_regime.py::test_analyst_prompt_asks_all_eight_classes` 가 `CYCLE_CLASSES` 의
   모든 이름이 프롬프트 본문에 있는지와 `set(analyst.SCHEMA[...]["required"]) == set(regime.CYCLE_CLASSES)` 를 함께 검사한다.
   칸이 추가되면(그 자체가 `docs/25` §5 금지) 테스트가 깨진다.
4. **좋은 점 · VERIFIED** — 8칸을 **한 요청**으로 묻는 이유(비용 8배, 칸 사이 일관성)를 `build_request` docstring 에 적었다. 합성
   응답은 `mechanism`·`claim`·URL(`example.invalid`)에 합성이라고 적고 `synthetic: True` 를 `run` 이 보존한다 — 지우면 실제 판정과
   구분되지 않는다.
5. **좋은 점 · VERIFIED** — `summarize` 가 문서 없음을 "판정을 안 돌렸다는 뜻이지 중립이 아니다" 로 적는다 — 없는 것을 중립으로
   말하지 않는 §2 의 태도다.

## 테스트

- `tests/test_l2_regime.py`: 8칸 질의, 스키마에 종목 칸 없음, 금지문 존재, 스키마의 증거·무효화 필수, `summarize` 의 "없음 ≠ 중립",
  `run` 결과 모양과 검증 통과, daily 레짐 블록.
- `tests/test_hedge_fund_invariants.py`: 매크로 분석가 프롬프트·스키마 불변식(행 223·271 부근).
- 공백: 칸 일부가 빠진 응답이 `run`→`validate` 를 통과하는 경로(현재 테스트는 8칸 완비 응답만 쓴다), 증거 날짜가 `asof`
  이후인 응답 — 테스트가 없다.
