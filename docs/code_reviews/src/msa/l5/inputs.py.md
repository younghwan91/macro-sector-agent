# src/msa/l5/inputs.py

L5 의 입력 계약 — `picks.csv`(테마별 종목 후보), `theses/*.yaml`(테마 논지와 확신도), `cases.yaml`(사망 사례 낙폭 표) 세 파일의 형식과 로더를 정의한다. 형식을 어기면 조용히 건너뛰지 않고 `InputError`(exit 1)를 던진다.
L5 의 맨 앞단이다. L4·L3 와는 이 파일 계약으로만 결합하고(`pipeline/assemble.py` 가 그 파일을 만든다), `l5/run.load_inputs` → `risk`·`ladders`·`optimize` 로 흐른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `PICK_ROLES`·`CONFIDENCE_SOURCES`·`CASE_TYPES` | 허용값 튜플 | 상수 | — | 로더, `pipeline/assemble.py` |
| `PICKS_REQUIRED_COLUMNS`·`PICKS_OPTIONAL_COLUMNS` | 열 계약 | 상수 | — | `load_picks`, `pipeline/assemble.py` |
| `InputError` | `RefusedInput, ValueError` (exit 1) | 예외 | — | 전 로더 |
| `Pick` | frozen — theme·ticker·role·entry_price·adv20_usd·…·`is_anchor`·`barbell_labeled` | — | — | `ladders`, `run`, `positions` |
| `load_picks` | `(path)` | `list[Pick]` | `InputError` | `load_inputs`, 테스트 |
| `ThesisInput` | frozen — c·출처·horizon·invalidations·triggers·편입 가능·gate status·축1 | — | — | `ladders`, `run` |
| `parse_thesis` | `(raw, *, where)` | `ThesisInput` | `InputError` | `load_theses`, 테스트 |
| `load_theses` | `(dir_path)` | `dict[theme, ThesisInput]` | `InputError` | `load_inputs` |
| `CaseSource`·`Case` | frozen + `usable_for_loss`·`unusable_reason()`·`matches()` | — | — | `risk.scenario_loss` |
| `CaseTable` | `(cases, path, exists)` + `for_theme(theme, cluster)` | `list[Case]` | — | `risk.scenario_loss` |
| `load_cases` | `(path \| None)` | `CaseTable` | `InputError` | `load_inputs` |
| `PortfolioInputs` | `(picks, theses, cases, capital_usd, cluster_caps)` + `themes()` | — | — | `run.build_portfolio` |
| `load_inputs` | `(inputs_dir, *, cases_path, capital_usd=None, cluster_caps=None)` | `PortfolioInputs` | `InputError` | `run.run_portfolio`, 테스트 |

## 데이터 흐름

**입력**: `<inputs>/picks.csv`, `<inputs>/theses/*.yaml|*.yml`, 케이스 표(기본 `state/cases/cases.yaml`, `run_portfolio` 가 `paths().cases` 로 채운다). DuckDB·환경변수·LLM 은 쓰지 않는다.

**변환**
- `load_picks`: 필수 열(theme·ticker·role) 확인, **모르는 열이면 거부**, role 허용값, 티커 대문자화·중복 거부(한 종목은 한 테마), `min_weight ∈ [0,1]`, 실수 열 파싱, `split_first_leg` 은 `coerce.opt_bool`, TP 가격(`tp_p50_price`·`tp_p75_price`)이 `entry_price` 이하면 거부. 0행이면 거부.
- `parse_thesis`: theme_id, `cycle_confidence ∈ [0,1]`(bool 제외), `cycle_confidence_source ∈ {human, referee}`, invalidations ≥ 1(관측문·action), `horizon_months` 정수 둘·`0 < lo ≤ hi`, `gate_result.portfolio_eligible`(없으면 True)과 status 가 contested/rejected 면 편입 불가, 축1 `axis1_available`.
- `load_theses`: 파일마다 `read_thesis_yaml` → `parse_thesis`, 같은 테마 둘이면 거부, 0개면 거부.
- `_parse_case`: id·type, 낙폭 `(0, 1]` 또는 null, sources(매핑이면 url 필수, 아니면 문자열 그대로), `verified=true` 인데 sources 가 비면 거부.
- `load_cases`: 경로가 없거나 파일이 없으면 빈 표 + `exists=False`(경고 로그), 중복 id 거부.
- `load_inputs`: picks 의 테마 중 thesis 가 없는 것이 있으면 거부.

**출력**: `PortfolioInputs`(메모리). 파일을 쓰지 않는다.

**오류·종료 코드**: 모든 계약 위반은 `InputError`(= `RefusedInput`, exit 1)다.

## 불변식·규칙

- **§2**: 모르는 열·중복 티커·thesis 없는 테마는 거부. 케이스 파일이 없다는 사실을 `exists=False` 로 들고 다녀 계획서에 찍게 한다. TP 가 진입가 이하인 행은 값을 고치지 않고 거부한다(2026-08-26 리뷰 사례).
- **§3**: 케이스 낙폭은 `type: death`·`verified: true`·sources ≥ 1·낙폭 있음 네 조건을 모두 만족해야 `L_i` 의 숫자가 된다(`Case.unusable_reason`). `verified: true` 인데 출처가 없으면 로드 단계에서 거부.
- **§5**: invalidations 가 비면 거부 — Tier-1 스탑의 근거.
- **§4**: L5 는 종목을 고르지 않는다. picks 는 L4(결정론) 산출이고, `rank_score` 는 표기용이며 어느 모듈도 읽지 않는다.
- **M6 캘리브레이션**: `cycle_confidence_source` 를 필수로 받아 누가 c 를 만들었는지 계획서에 남긴다.

## 심층 리뷰

1. **[위험 · VERIFIED] 문자열 출처 하나면 빈 값이어도 `verified` 사례가 된다.** `_parse_case` 는 sources 항목이 매핑이 아니면 `srcs.append(CaseSource(url=str(s)))` 로 무엇이든 받는다. `sources: [""]` 나 `sources: [null]`(→ `"None"`)이면 `srcs` 가 비지 않아 `verified and not srcs` 검사를 통과하고, `unusable_reason` 의 `not self.sources` 도 통과한다. 매핑 경로는 `if not url:` 로 빈 url 을 거부하는데 문자열 경로는 그 검사가 없다. §3 의 "출처 없는 낙폭은 예산 숫자가 되지 않는다" 가 이 표기로 뚫린다.
2. **[개선 · VERIFIED] `CaseTable.for_theme` 은 머리말과 다르게 합집합을 돌려준다.** 머리말은 "테마 매칭은 `theme_ids` 우선, 없으면 `clusters` 로 넓힌다" 라고 적지만, `Case.matches` 는 `theme_id in self.theme_ids` 이거나 `cluster in self.clusters` 면 참이고 `for_theme` 은 둘을 구분하지 않는다. 테마 전용 사례가 있어도 같은 클러스터의 더 깊은 사례가 함께 후보가 되고, `risk.scenario_loss` 가 그중 낙폭 최대를 고르므로 결과는 문서보다 보수적이다. 동작과 문서 중 하나를 맞춰야 한다(값을 바꾸는 문제가 아니라 규칙의 서술 문제다).
3. **[개선 · VERIFIED] `entry_price ≤ 0` 을 거부하지 않는다.** `_check_tp_above_entry` 는 `if entry is None or entry <= 0: return` 으로 빠지고, 다른 곳에서도 음수·0 진입가를 막지 않는다. 하류는 각자 처리한다 — `ladders.build_position_plan` 은 가격을 비우고(`e > 0` 일 때만), `positions` 는 제안 전체를 거부한다. 계약 단계에서 거부하면 "가격이 왜 `—` 인가" 가 한 곳에서 설명된다.
4. **[위험 · SUSPECTED] 따옴표로 감싼 `"false"` 가 참이 된다.** `parse_thesis` 의 `eligible = bool(pe)`, `axis1 = bool(ud["axis1_available"])`, `_parse_case` 의 `verified = bool(raw.get("verified", False))` 는 문자열 `"false"` 를 `True` 로 읽는다. YAML 의 맨 `false` 는 bool 로 파싱되므로 손으로 따옴표를 붙였을 때만 일어난다. `split_first_leg` 은 `coerce.opt_bool` 로 엄격히 읽는데 이 세 곳은 그렇지 않다. 특히 `portfolio_eligible: "false"` 는 편입 불가 테마를 편입 가능으로 바꾼다(단, status 가 contested/rejected 면 별도로 막힌다).
5. **[좋은 점 · VERIFIED] 계약 밖의 열을 조용히 버리지 않는다.** `unknown` 열이 있으면 "계약 밖의 열은 조용히 버리지 않는다" 로 거부한다. 열 이름 오타(`entry_prce`)가 "가격 없음" 으로 둔갑하지 않는다.
6. **[좋은 점 · VERIFIED] 케이스 표의 부재를 사실로 들고 다닌다.** `load_cases` 는 파일이 없을 때 예외 대신 `exists=False` 빈 표를 돌려주고, `run.build_portfolio` 가 이것으로 "C1-(ii) 시나리오 제약이 한 테마도 계산되지 않았다" 경고를 낸다. M6 이전 운영(케이스 없음)을 막지 않으면서 숨기지도 않는다.
7. **[좋은 점 · VERIFIED] 확신도의 출처를 필수로 받는다.** `cycle_confidence_source` 가 없으면 "캘리브레이션 표본이 될 수 없다" 로 거부한다. bool 확신도도 거른다.

## 테스트

- `tests/test_l5_portfolio.py`: `test_load_picks_contract`, `test_parse_thesis_requires_invalidations_and_source`, `test_cases_example_file_loads_and_is_all_unverified`, `test_cases_verified_without_sources_rejected`, `test_load_inputs_rejects_missing_thesis`, `test_portfolio_inputs_themes_sorted`.
- `tests/test_l5_positions.py`, `tests/test_pipeline_assemble.py`(23개)가 `Pick`·열 계약을 간접 사용한다.
- **빈틈**: 문자열 출처 `""`(관찰 1), 테마 전용 대 클러스터 사례의 우선순위(관찰 2), `entry_price ≤ 0`(관찰 3), 따옴표 `"false"`(관찰 4). `_check_tp_above_entry`(TP ≤ 진입가 거부)를 직접 재는 테스트도 `tests/` 에서 찾지 못했다.
