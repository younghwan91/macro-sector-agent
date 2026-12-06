# src/msa/l4/axes.py

`features.FeatureSet.frame` 을 받아 하드 제외 판정, 미적용·미판정 계수, 3축(S·T·M) 원점수와 테마 내 백분위, 종합 점수와 순위를 만드는 순수 함수 모음이다. 스토어를 모른다.
2026-08-24 이후 이 모듈의 두 절반은 지위가 다르다. `hard_filters`/`hard_filter_flags` 는 **선정**하고, `score`(백분위·`composite`·`rank`)는 **관찰 지표**다. `picks.rank_theme`(오늘의 경로)과 `backtest.month_panel`(백테스트 경로)이 같은 순서로 부른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `disabled_penalty_note` | `()` | 꺼진 감점 한 줄 또는 `""` | — | `picks.render_report`, `pipeline/daily.py`, `tests/test_l4_axes.py` |
| `hard_filter_flags` | `(frame)` | 사유 코드별 bool 표(`HARD_REASON_CODES`) | `AssertionError`(열 누락, `_check_columns`) | `hard_filters`, `backtest.month_panel`, `tests/test_l4_axes.py`, `tests/test_l4_backtest.py` |
| `unapplied_filter_flags` | `(frame)` | `E2`·`E3` 미적용 bool 표 | `AssertionError` | `picks._unapplied_filters`, 테스트 |
| `survival_unjudged_flags` | `(frame)` | `E4`·`E5`·`E6` 미판정 bool 표 | `AssertionError` | `survival_unjudged_reason`, 테스트 |
| `survival_unjudged_reason` | `(frame)` | 종목별 미판정 사유 문자열 | `AssertionError` | `picks.rank_theme`, 테스트 |
| `hard_filters` | `(frame)` | `reason`(str), `excluded`(bool) | `AssertionError` | `picks.rank_theme`, 테스트 |
| `survival` | `(frame)` | `s_raw`, 하위 3항목, `penalties`, `n_penalties`, `n_penalty_evaluable`, `s_inputs_missing`, `s_partial` | — | `score`, 테스트 |
| `torque` | `(frame)` | `t_raw`, `t_n_inputs`, `t_inputs_missing`, `tp_<comp>` | — | `score`, 테스트 |
| `timing_components` | `(frame)` | M 6개 구성 요소 표 | — | `timing`, `backtest.month_panel`, 테스트 |
| `timing` | `(frame)` | `m_raw`, `m_n_inputs`, `m_inputs_missing` | — | `score`, 테스트 |
| `score` | `(frame)` | 위 전부 + `s_pct, t_pct, m_pct, composite, composite_partial, rank`(정렬됨) | `AssertionError` | `picks.rank_theme`, `backtest.month_panel`, 테스트 |
| `declared_constants` | `()` | `meta.json` 용 선언값 dict | — | `picks.run_picks`, `backtest.run_backtest_frames`, 테스트 |
| 상수 | `RUNWAY_MIN_Q`(4), `ND_EBITDA_EXCLUDE`(6), `ND_EBITDA_PENALTY`(4), `MATURITY_WALL_EXCLUDE`(0.5), `INTEREST_COVERAGE_MIN`(1), `DILUTION_MAX`(0.15), `ADV_MIN_USD`($2M), `PRICE_MIN`($2), `RUNWAY_CAP_Q`(8), `S_WEIGHTS`(0.40/0.30/0.30), `AXIS_WEIGHTS`(0.40/0.40/0.20), `T_MIN_INPUTS`·`M_MIN_INPUTS`(3), `PENALTY_ENABLED`, `HARD_REASON_*`, `FILTER_UNAPPLIED_*`, `SURVIVAL_UNJUDGED_*`, `S_COMPONENTS`, `M_COMPONENTS`, `T_COMPONENTS` | — | — | `backtest.py`(INDICATORS·사유 코드), `structures`(간접), `basis.py`(근거 등록), `pipeline/daily.py` |

## 데이터 흐름

입력은 `FEATURE_COLUMNS` 전부를 가진 특성 표 하나다. 스토어·파일·환경변수를 읽지 않는다. PIT 는 상류(`features.build_features`)가 이미 끝냈고, 이 모듈은 백테스트 경로와 오늘의 경로에서 같은 계산을 한다. 다만 **백분위의 모집단이 호출자가 넘긴 표**라는 점이 경로 정합성의 조건이다. 두 호출자 모두 하드 제외 통과 집합(적격 표)을 넘긴다.

1. **하드 제외** (`hard_filter_flags`): 지금 실제로 `True` 가 나올 수 있는 코드는 둘이다.
   - E1: `has_fund & (cash_runway_q < 4)`.
   - E2: `has_fund & ~금융업 & (net_debt_ebitda > 6)`.
   - E3·E4·E5·E6 은 2026-08-26 이후 상수 `False` 열이다(코드는 시도 수 정산을 위해 남는다).
2. **미적용 계수** (`unapplied_filter_flags`): `has_fund & (열 결측 | 금융업)` 을 E2·E3 각각에 대해 센다.
3. **미판정 계수** (`survival_unjudged_flags`): E4(런웨이 NaN), E5(재무 없음), E6(비금융 ND NaN). 사유 문자열이 `ranking.csv` 의 `survival_unjudged` 열이 된다.
4. **S** (`survival`): `runway_score = clip(runway/8, 0, 1)`(∞→1), `leverage_score = 1 − clip(ND/6, 0, 1)`, `penalty_score = 1 − 발동/평가가능`(꺼진 항목은 분자·분모 모두 제외). 가용 하위 항목 가중치로 재정규화해 `s_raw`.
5. **T** (`torque`): 6개 구성 요소의 테마 내 백분위(불리언은 0/1) 평균. 입력 3개 미만이면 NaN.
6. **M** (`timing`): `stage2`·`vcp_base`·`above_50d`(0/1), `rs_rating/100`, `from_52w_low`·`rvol_expansion` 의 백분위 평균. 입력 3개 미만이면 NaN.
7. **종합·순위** (`score`): 축 백분위에 `AXIS_WEIGHTS`, 결측 축은 재정규화하고 `composite_partial` 표시. 정렬은 `composite ↓ → s_pct ↓ → ticker ↑`, NaN 은 맨 뒤. `rank` 는 1부터.

출력은 index ticker 의 점수 표다. 파일을 쓰지 않는다.

## 불변식·규칙

- **§1 (선언값 고정)**: 모든 임계·가중치가 모듈 상단 상수이고 docstring 이 근거(또는 근거 없음)를 적는다. `AXIS_WEIGHTS` 는 선정에 쓰이지 않는다고 명시돼 있다. `assert abs(sum(S_WEIGHTS)...)` 와 `assert set(PENALTY_ENABLED) == set(PENALTY_ITEMS)` 가 선언의 정합성을 import 시점에 검사한다. 이 리뷰는 값을 옮기자고 하지 않는다.
- **§2 (조용한 절단 금지)**: 결측은 감점의 분모에서 빠지고(`n_eval` 이 `ev` 만 센다), 축은 `*_MIN_INPUTS` 미만이면 NaN 이 되며, 재정규화는 `s_partial`·`composite_partial` 로 표시된다. 미적용(E2·E3)과 미판정(E4~E6)은 제외 대신 세어서 산출물에 싣는다. 꺼진 감점은 `disabled_penalty_note` 와 `declared_constants()["penalty"]["disabled"]` 로 매번 적힌다.
- **§4 (결정론 선정)**: 순위 동률 처리가 `_tk` 열로 결정론이다. 선정은 하드 제외 통과 여부 하나로만 갈린다.
- **하드 제외는 스코어가 아니다**(`docs/06` §2): `hard_filters` 는 `score` 와 독립이고 먼저 돈다.

## 심층 리뷰

1. **버그 의심 · VERIFIED — E3 "미적용" 계수가 실제 적용 범위와 맞지 않는다.**
   `hard_filter_flags` 는 `out["E3"] = pd.Series(False, index=frame.index)` 로 E3 를 **누구에게도** 적용하지 않는다. 그런데 `unapplied_filter_flags` 는 E3 를 `has_fund & (maturity_wall_12m.isna() | 금융업)` 인 종목만 "미적용" 으로 센다. `maturity_wall_12m` 값이 있는 비금융 종목은 "적용됐다" 로 계상되는 셈이다. `picks.render_report` 가 이 수를 "평가 대상 N 중 입력 없음 M" 으로 싣고 "E3 는 … 있는 종목에서만 걸린다" 고 적으므로, 산출물이 실제로는 존재하지 않는 필터를 건 것처럼 읽힌다. `tests/test_l4_axes.py::test_debt_ratios_are_not_applied_to_financials` 의 `assert not ua.loc["MFG", "E3"]` 가 이 불일치를 고정하고 있다. `CLAUDE.md` §2 가 막으려는 "필터가 있는 척" 과 같은 종류다.
2. **위험 · VERIFIED — `declared_constants()["hard"]` 가 꺼진 하드 항목을 살아 있는 것처럼 싣는다.**
   `"maturity_wall_exclude": MATURITY_WALL_EXCLUDE` 가 `hard` 블록에 그대로 있고, E3 가 자르지 않는다는 표시가 없다. `going_concern` 에는 `"input unavailable"` 을 붙였으면서 만기벽에는 붙이지 않았다. `meta.json` 을 읽는 사람은 0.5 하드 컷이 돌았다고 읽는다. 값을 바꾸자는 것이 아니라 상태 표시를 붙이자는 것이다.
3. **개선 · VERIFIED — `hard_filters` 의 E2 사유 문구가 EBITDA 결측을 적자로 적는다.**
   `nd_unit = (frame["nd_basis"] == "ebitda").map({True: "EBITDA", False: "시총(EBITDA≤0 대체)"})` 는 `nd_basis == "mcap_missing"`(EBITDA 결측, 흑자일 수도 있음)도 "EBITDA≤0 대체" 로 찍는다. `features.py` 가 2026-08-25 에 바로 이 혼동(GSL·CMRE)을 고치려고 `mcap_missing` 을 따로 만들었는데, 제외 사유 문구에서는 다시 합쳐진다. `excluded.csv` 의 `reason` 에 남는 문구다.
4. **위험 · VERIFIED — 금융업 예외가 하드 제외(E2)에만 있고 S 원점수의 부채 항목에는 없다.**
   `survival` 의 `"nd_ebitda_gt4": (nd.notna(), nd > ND_EBITDA_PENALTY)` 와 `leverage_score` 는 섹터를 보지 않는다. 은행은 `leverage_score≈0` 과 감점을 함께 받는다. `FILTER_UNAPPLIED_SECTORS` docstring 이 "그 비율은 금융업에서 정의되지 않는다" 고 선언했으므로 같은 원칙이 관찰 지표(`s_raw`·`composite`)에는 적용되지 않는 비대칭이다. `composite` 가 선정하지 않으므로 선정 피해는 없고, 리포트 표시 순서(`rank`)에만 영향이 있다. 비슷하게 E1(런웨이)도 금융업에 걸리는데, 은행의 FCF 는 대출 증감이 섞여 런웨이의 의미가 약하다. 이것은 `docs/20` 류의 새 선언이 필요한 열린 질문이고 여기서 값을 정할 일은 아니다.
5. **위험 · VERIFIED — 레드플래그 4종이 평가 가능 여부와 무관하게 "평가됨" 으로 센다.**
   `checks[f"rf_{key}"] = (has_fund, flags.str.contains(key, regex=False))` 는 재무가 있으면 무조건 분모에 넣는다. 그러나 `vendor/redflags.detect_red_flags` 는 이력이 짧으면(예: `consecutive_operating_loss` 는 `STREAK_YEARS` 년 필요, `annual_rows_for` 가 0~1행만 낼 때) 판정하지 못하고 플래그를 내지 않는다. 금융업의 `zombie_streak` 도 같다. 그 결과 "판정 못함" 이 "통과" 로 세어져 `penalty_score` 가 올라간다. 모듈 docstring 의 "입력이 없는 항목은 분모에서 뺀다 — 없는 것을 통과로 세지 않는다" 와 어긋난다. 관찰 지표에만 영향이 있다.
6. **개선 · VERIFIED — docstring 이 2026-08-26 이전 판을 서술한다.**
   `hard_filters` docstring 은 "재무가 없는(신선도 탈락) 종목도 제외한다 … 런웨이(E4) · 순부채/EBITDA(E6)" 라고 쓰지만 코드는 E1·E2 만 자른다. 모듈 docstring 의 "계산된 하드 항목의 판정 불가는 하드 제외" 항목, `PENALTY_ENABLED` 주석의 "하드 제외(E1~E7)" 도 같다. 함수 안의 주석은 최신이므로 읽는 사람이 둘 중 무엇을 믿을지 헷갈린다.
7. **좋은 점 · VERIFIED** — NaN 처리가 일관된다. 모든 비교 결과에 `.fillna(False)` 를 붙이고, `penalty_score` 는 `n_eval.replace(0, np.nan)`, `s_raw`·`composite` 는 `wsum.replace(0, np.nan)` 으로 0 나눗셈을 NaN 으로 바꾼다. 순위 정렬은 `na_position="last"` 와 ticker 타이브레이커로 결정론이다.
8. **좋은 점 · VERIFIED** — 꺼진 감점(`adv_lt_2m`·`price_lt_2`)을 분자·분모 모두에서 빼는 방식은 남은 항목의 상대 비중을 유지하고, 되살리는 경로가 플래그 하나라는 점이 명확하다.

## 테스트

- `tests/test_l4_axes.py` (27개): 사유 문구, 미판정 표시, 만기벽 미적용, 사유 코드 분류, 벡터화 동치, 경계값(초과/미만), 런웨이 상한·∞, 레버리지·감점, 결측의 분모 처리, T 최소 입력, M 구성 요소, 종합 가중·부분 표시, 셔플 결정론, 바벨, `rank_theme` 계수, 꺼진 감점 공지, 금융업 미적용, 섹터 미상 시 필터 적용.
- `tests/test_l4_backtest.py`: `test_hard_filter_flags_agree_with_hard_filters_and_map_to_e1_e6`, `test_timing_components_average_to_m_raw`.
- 공백:
  - "E3 는 아무에게도 적용되지 않는다" 와 "미적용 계수" 의 정합성을 검사하는 테스트가 없다. 오히려 기존 테스트가 불일치를 고정한다(심층 리뷰 1).
  - `nd_basis="mcap_missing"` 일 때의 E2 사유 문구 테스트가 없다(심층 리뷰 3).
  - 이력이 짧아 레드플래그를 판정하지 못한 종목의 `n_penalty_evaluable` 테스트가 없다(심층 리뷰 5).
