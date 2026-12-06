# src/msa/l5/ladders.py

`docs/07-portfolio.md` §3(물타기 3단)·§4(Tier-2 자본 스탑·시간 스탑)·§5(TP 3단)의 산술을 담는 모듈이다. 확신도 구간별 사다리 비율, 2·3단 발동가, Tier-2 두 규칙("평단 −35%" 와 "포지션 손실 = 총자본 8%" 중 먼저 오는 쪽), 시간 스탑, TP 가격을 종목 하나의 `PositionPlan` 으로 묶는다.
L5 의 SOCP 다음 단계다(`run.build_portfolio` → `build_position_plan`). `tier2_rules` 는 같은 규칙을 세 곳(`build_position_plan` 완납 투영, `positions` 1단 체결 시점, `ops/check.py` 현재 체결 상태)이 공유하는 단일 출처다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `LADDER_HIGH`·`LADDER_MID`·`LADDER_LOW` | `(.60,.25,.15)`·`(.50,.30,.20)`·`(.35,.35,.30)` | 상수 | — | `ladder_fractions` |
| `LADDER_C_HIGH`·`LADDER_C_MID`·`LADDER_C_MIN` | `0.75`·`0.60`·`0.50` | 상수 | — | 좌동 |
| `ADD2_DRAWDOWN`·`ADD3_DRAWDOWN` | `0.13`·`0.23` | 상수 | — | `ladder_math`, `positions` |
| `TIER2_FROM_AVG`·`TIER2_CAPITAL_LOSS` | `0.35`·`0.08` | 상수 | — | `tier2_rules`, `run`(예산 역산) |
| `TIER2_RULE_AVG`·`TIER2_RULE_CAPITAL` | `"avg−35%"`·`"capital 8%"` | 상수 | — | `plan`, `positions`, `ops/check.py` |
| `THEME_CAP_FOR_LOSS` | `0.35` | 상수 | — | `ladder_math`, `run` |
| `TP1_R_MULTIPLE`·`TP2_PEAK_RECOVERY`·`RUNNER_TRAIL`·`RUNNER_MA_WEEKS` | `2.0`·`0.50`·`0.25`·`10` | 상수 | — | `build_position_plan`, `plan`, `positions` |
| `LadderError` | `RefusedInput, ValueError` (exit 1) | 예외 | — | `ladder_fractions` |
| `ladder_fractions` | `(c)` | 3단 비율 | `LadderError`(c < 0.5) | `ladder_math` |
| `LadderMath`·`ladder_math` | `(c)` — 초기가 1.0 정규화 | `LadderMath` | `LadderError` | `build_position_plan`, 테스트 |
| `Tier2Rules`·`tier2_rules` | `(avg_basis, weight)` | `Tier2Rules` | — | `build_position_plan`, `l5/positions.py`, `ops/check.py` |
| `add_months` | `(d, months)` | `date` | — | `build_position_plan` |
| `PositionPlan` | frozen + `tier2_vs_initial`·`runner_trail`·`as_dict()` | — | — | `run`, `plan`, `positions` |
| `build_position_plan` | `(pick, thesis, *, target_weight, asof)` | `PositionPlan` | `LadderError` | `run.build_portfolio` |

## 데이터 흐름

**입력**: `Pick`(진입가·P50·P75·직전 고점·split 플래그·메모), `ThesisInput`(c·horizon·invalidations·triggers), 목표 비중(SOCP 해, 동일가중 되돌림 뒤), `asof`. 파일·DB·환경변수를 읽지 않는다.

**변환**
1. `ladder_fractions(c)`: c ≥ 0.75 → 60/25/15, ≥ 0.60 → 50/30/20, ≥ 0.50 → 35/35/30, 미만이면 `LadderError`.
2. `ladder_math`: 단가 `(1, 0.87, 0.77)`, 완납 평단 `Σ f·p`, 평단 −35% 가격, 손실 기여 `0.35 × 0.35`.
3. `tier2_rules(avg, w)`: `avg_rule = avg·0.65`, `w > 0.08` 이면 `capital_rule = avg·(1 − 0.08/w)`, 둘 중 **높은**(먼저 닿는) 쪽이 유효.
4. `build_position_plan`: 단별 비중 `w·f`, 진입가가 있으면 단가·Tier-2 가격·`R = e − 유효 스탑가`·TP1 `e + 2R`·TP2(고점 50% 회복가, 고점 > e 일 때), 시간 스탑 `asof + horizon_hi 개월`.

**출력**: `PositionPlan`(메모리). `as_dict()` 가 `diagnostics.json` 의 `positions[]` 가 되고, `run.write_outputs` 가 `weights.csv` 를 쓴다.

**오류 경로**: `LadderError`(exit 1)는 c < 0.5 일 때뿐이고, `run` 은 C6 통과 테마만 넘기므로 정상 경로에서는 나지 않는다.

## 불변식·규칙

- **§1**: 모든 값이 docs/07 §3~§5 표의 선언값이고, 머리말이 "M0.1 에서 정정한 산술"(50/30/20 → 평단 0.9150, Tier-2 0.5948)을 테스트로 고정한다고 적는다. 이 리뷰는 값의 조정을 제안하지 않는다.
- **§5·Tier-1**: 무효화 조건을 가격으로 바꾸지 않고 `tier1_invalidations` 로 그대로 싣는다. 물타기는 "논지 상태에 조건부" 라는 사실을 머리말과 계획서가 함께 적는다.
- **§8**: 가격을 계산할 뿐 주문을 만들지 않는다.
- Tier-2 는 가격과 하락률을 **같은 규칙**의 짝으로 낸다(`tier2_effective_price` ↔ `tier2_effective_vs_initial`).

## 심층 리뷰

1. **[위험 · VERIFIED] 같은 선언값이 두 곳에 있다.** `LADDER_C_MIN = 0.50  # = C6 최소 확신도` 는 `l3.gates.PORTFOLIO_MIN_CONFIDENCE` 와 같은 값을 문자로 다시 적는다. `optimize.MIN_CONFIDENCE` 는 바로 이 갈라짐을 막으려고 gates 에서 가져온다("두 곳에 두면 한쪽만 옮겨도 조용히 갈라진다 (2026-08-28)"). `THEME_CAP_FOR_LOSS = 0.35  # C3 테마 상한` 도 `optimize.CAP_THEME` 의 복제다. 편입선이 옮겨지면 C6 은 통과했는데 `ladder_fractions` 가 `LadderError` 를 던지는(또는 그 반대) 상태가 생긴다. 값을 바꾸자는 것이 아니라 출처를 하나로 하자는 것이다.
2. **[개선 · VERIFIED] 자본 8% 규칙은 C3 가 걸린 해에서는 이길 수 없다.** 자본 규칙이 평단 규칙보다 높으려면 `0.08/w < 0.35`, 즉 `w > 0.2286` 이어야 한다. `optimize` 의 C3 종목 상한이 `CAP_STOCK = 0.15` 이므로 완화 없는 해(stage 0)에서는 `build_position_plan` 의 `tier2_rules(lm.avg_cost, target_weight)` 가 항상 `TIER2_RULE_AVG` 를 낸다. 자본 규칙은 C3 를 뺀 완화 1·2단에서만 살아난다. 동작은 docs/07 §4 그대로이지만, "둘 중 먼저 오는 쪽" 의 두 번째 규칙이 정상 경로에서 잠들어 있다는 사실이 문서·계획서 어디에도 없다. `positions.py` 머리말만 1단 기준으로 "0.2286 을 넘을 때만" 을 적는다.
3. **[개선 · VERIFIED] 사다리·TP 상수가 basis 레지스트리에 없다.** `src/msa/basis.py` 는 `msa.l5.optimize`·`msa.l5.risk` 상수만 등록한다(`_L5O, _L5R`). 사다리 비율·구간·발동가·Tier-2·TP 배수는 이 파일 머리말 표와 docs/07 만이 근거를 적는다. §1 의 "선언하고 근거를 적는다" 는 지켜지지만, `docs/24-basis-registry.md` 를 근거의 단일 목록으로 읽는 사람에게는 보이지 않는다.
4. **[개선 · VERIFIED] `split_first_leg` 이 비중에 반영되지 않는다.** `leg_w = (target_weight * f[0], …)` 는 분할 여부와 무관하고, `split_first_leg` 은 그대로 복사돼 `plan` 의 "1단 25+25 분할" 표기와 `positions` 의 note 로만 간다. docs/07 §3 이 말하는 분할(1단을 둘로)이 가격·시점 없이 문구로만 남아, `msa check` 는 1단을 한 번의 체결로 본다.
5. **[개선 · VERIFIED] `tp2_r_price` 라는 이름이 내용과 다르다.** 필드 주석은 "직전 고점 50% 회복가" 이고 R 배수와 무관하다. `positions`·`plan` 이 모두 "고점 50% 회복" 으로 옮겨 적으므로 동작 문제는 없지만, `tp1_price`(+2R)와 나란히 있어 오독하기 쉽다.
6. **[위험 · SUSPECTED] 시간 스탑이 계획 실행일에서 다시 잰다.** `time_stop=add_months(asof, thesis.horizon_months[1])` 의 `asof` 는 `msa portfolio` 실행일(기본 오늘)이다. 같은 논지로 월마다 다시 돌리면 시간 스탑이 매번 한 달씩 밀린다. 실제 보유분의 시간 스탑은 `positions.yaml` 에 고정되므로(제안 → 사람이 승격) 운영상 피해는 제한적이지만, 계획서만 보는 사람에게는 "논지 기준일 + horizon" 이 아니라 "이번 실행일 + horizon" 이 보인다.
7. **[좋은 점 · VERIFIED] Tier-2 를 한 함수로 세 곳이 공유한다.** `tier2_rules` 의 docstring 표가 기준가·비중을 호출자별로 밝히고, 라벨(`TIER2_RULE_*`)과 가격이 같은 판정에서 나온다. `w ≤ 0.08` 이면 자본 규칙이 −100% 보다 멀어 `None` 으로 둔다.
8. **[좋은 점 · VERIFIED] 진입가가 없어도 비율은 낸다.** `tier2_effective_vs_initial` 이 배수로 계산돼 가격이 `—` 인 행에서도 "초기가 대비 몇 %" 가 계획서에 찍힌다.

## 테스트

- `tests/test_l5_portfolio.py`: `test_ladder_math_matches_docs07_table`, `test_ladder_below_min_confidence_rejected`, `test_position_plan_prices_and_time_stop`, `test_position_plan_capital_rule_when_weight_large`, `test_tier2_effective_pairs_price_and_drawdown_in_both_cases`, `test_weights_csv_tier2_columns_are_one_pair`.
- `tests/test_l5_positions.py::test_tier2_capital_rule_reaches_positions_yaml_and_check`.
- **빈틈**: `LADDER_C_MIN` 과 `PORTFOLIO_MIN_CONFIDENCE` 의 동일성(관찰 1), C3 상한 아래에서 자본 규칙이 잠드는 사실(관찰 2)을 재는 테스트가 없다.
