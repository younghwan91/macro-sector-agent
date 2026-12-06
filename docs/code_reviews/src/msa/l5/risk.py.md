# src/msa/l5/risk.py

L5 의 리스크 입력을 만드는 모듈이다 — 축소 공분산 `Σ`(종목 수익률 또는 테마 EW 지수 사상), ENB(분산 엔트로피, 리포트 지표), 과거 유사 국면 낙폭, 사망 사례에서 온 시나리오 손실 `L_i = max(과거 항, 사례 항)`.
L5 에서 SOCP 앞단이다. `run.build_portfolio` 가 `load_theme_ew_returns`·`scenario_losses_for_themes`·`theme_covariance`/`stock_covariance_from_returns`·`map_theme_cov_to_stocks`·`effective_number_of_bets` 를 부르고, 결과가 `optimize.Problem` 의 `sigma`·`scenario_loss` 와 계획서의 `L` 줄이 된다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `COV_LOOKBACK_MONTHS`·`SHRINK_DELTA`·`MONTHS_PER_YEAR` | `60`·`None`(표본 추정)·`12` | 상수 | — | `theme_covariance`, `basis.py` |
| `RiskInputError` | `RefusedInput, ValueError` (exit 1) | 예외 | — | 공분산·캐시 |
| `load_theme_ew_returns` | `(cache_dir, themes=None)` | date × theme 일별 | `RiskInputError`(캐시 없음) | `run.run_portfolio` |
| `monthly_returns`·`filled_gap_days`·`index_level` | 일별 → 월간 / 메운 일수 / 누적 지수 | — | — | `run`, 내부 |
| `optimal_shrinkage_delta` | `(returns, sample)` | `δ̂*` | — | `_shrunk_cov`, 테스트 |
| `shrink_constant_correlation` | `(sample, delta=0.5)` | 축소 Σ | `ValueError`(δ 범위) | `_shrunk_cov`, 테스트 |
| `CovarianceResult` | frozen — sigma·labels·source·lookback·n_obs·shrink_delta·shrink_n_obs·window·notes | — | — | `run`, `plan` |
| `theme_covariance` | `(monthly, themes, *, asof, lookback_months=60, shrink_delta=None)` | `CovarianceResult` | `RiskInputError` | `run._covariance` |
| `stock_covariance_from_returns` | `(returns, tickers, *, asof, lookback_rows=252, …)` | `CovarianceResult` | `RiskInputError` | `run._covariance` |
| `map_theme_cov_to_stocks` | `(theme_cov, stock_themes, idio_vol_ann, labels)` | `CovarianceResult` | `RiskInputError` | `run._covariance` |
| `ENBResult`·`effective_number_of_bets` | `(sigma, w)` | ENB·p₁₂₃ | — | `run.build_portfolio` |
| `RegimeEpisode`·`HistoricalDrawdown` | 에피소드·최대 추가 손실 | — | — | `scenario_loss` |
| `current_drawdown` | `(level)` | `float \| None` | — | `scenario_losses_for_themes` |
| `further_loss_from` | `(case_drawdown, entry_drawdown)` | `float` | — | `scenario_loss`, 테스트 |
| `similar_regime_drawdown` | `(level, *, theme, threshold)` | `HistoricalDrawdown` | — | `scenario_losses_for_themes` |
| `ScenarioLoss`·`scenario_loss` | `(theme, *, cluster, hist, cases, entry_drawdown)` | `ScenarioLoss` | — | `run`, `plan` |
| `scenario_losses_for_themes` | `(themes, *, clusters, daily_ew, cases, asof)` | `dict[theme, ScenarioLoss]` | — | `run.build_portfolio` |

## 데이터 흐름

**입력**: L1 패널 캐시 `state/cache/l1_panel_*.parquet` 의 `ret_ew`(가장 최근 수정본 하나, 후보 테마만 parquet 필터), 선택 `<inputs>/returns.csv`(date × ticker), `picks.csv` 의 `idio_vol_ann`, `CaseTable`. DuckDB·환경변수·LLM 은 쓰지 않는다.

**변환**
- 공분산: 룩백 창 자르기(`asof` 이하 tail) → 최소 길이(월 12 / 일 60)·열별 관측 절반 이상 검사 → 쌍별 표본 공분산(`min_periods`) → `shrink_delta=None` 이면 **행 전체가 채워진 달**만으로 Ledoit-Wolf δ̂* 추정(T 가 작으면 note 경고) → 상수상관 타깃으로 축소 → 연율화. 테마 경로면 `Σ_stock = B Σ_theme Bᵀ + diag(σ²_idio)`(β=1).
- ENB: `Σ` 고유분해, `p_k = λ_k y_k² / wᵀΣw`, `exp(엔트로피)`, 상위 3개.
- `L_i`: 테마 지수(`index_level`, 첫 관측 뒤 결측 = 수익률 0) → `current_drawdown` = 누적 고점 대비 현재 낙폭 `e` → 과거 항 = `threshold = e` 로 잡은 에피소드들의 "진입 후 최저가까지 손실" 최대값 → 사례 항 = 매칭된 사용 가능 사례 중 낙폭 최대 `c` 로 `further_loss_from(c, e) = max(0, 1 − (1−c)/(1−e))` → 두 항이 모두 있을 때만 `max`, 어느 쪽이 구속했는지와 사유 목록.

**출력**: `CovarianceResult`·`ENBResult`·`ScenarioLoss`(메모리). `run` 이 `diagnostics.json` 과 계획서에 싣는다.

**오류·종료 코드**: `RiskInputError`(exit 1) — 캐시 없음, 열 없음, 관측 부족, 공분산 NaN. `shrink_constant_correlation` 의 δ 범위는 `ValueError`.

## 불변식·규칙

- **§1**: `SIMILAR_REGIME_DD`(−50%)와 `CASE_DEATH_FACTOR`(0.5)를 근거 없는 상수로 보고 2026-08-28 에 없앴다 — 두 항의 기준점을 현재 낙폭 하나로 맞춰 상수가 필요 없어졌다(docs/21·22). δ 는 논문이 계산법을 고정한 추정량이다. 룩백 60개월은 선언값이다. 이 리뷰는 어떤 값의 조정도 제안하지 않는다.
- **§2**: 결측일을 0 으로 메우는 동작은 그대로 두고 `filled_gap_days` 로 센다. 관측이 절반 미만인 열은 0 분산으로 넣지 않고 거부한다. `L_i` 를 못 만들면 `None` + 사유 — 0 으로 채우지 않는다. `entry_drawdown` 의 `None`(이력 없음)과 `0.0`(지금 고점)을 구분한다.
- **§3**: 사례 낙폭은 `Case.usable_for_loss`(사망·검증·출처·낙폭)를 통과한 것만 쓰고, 버린 사례마다 사유를 남긴다.

## 심층 리뷰

1. **[버그 · VERIFIED] 낙폭 100% 사례가 사례 항을 0 으로 만든다.** `inputs._parse_case` 는 낙폭을 `(0, 1]` 로 받는다(`if not 0.0 < ddv <= 1.0:`). 그런데 `further_loss_from` 은 `if not 0.0 <= entry_drawdown < 1.0 or not 0.0 <= case_drawdown < 1.0: return 0.0` 으로 `case_drawdown == 1.0` 을 범위 밖으로 보고 0 을 돌려준다. 산식대로면 `1 − 0/(1−e) = 1.0`(전손)이다. 더 나쁜 것은 `scenario_loss` 가 `best = max(usable, key=lambda c: c.drawdown_peak_to_trough or 0.0)` 로 **가장 깊은** 사례를 고른 뒤 이 함수를 부른다는 점이다 — 같은 테마에 −90% 사례가 함께 있어도 −100% 사례가 뽑혀 사례 항이 0 이 되고, `L_i` 는 과거 항만으로 정해진다. 사유도 `"사례 항 0 — 이미 사례 저점(−100%)보다 아래에 있다 (현재 −x%)"` 로 사실과 반대다. 상장 폐지·파산 사례는 사망 사례 표에서 드물지 않다. `tests/test_static_l5_risk.py::test_further_loss_out_of_range_inputs_are_zero` 의 `(1.0, 0.2)` 케이스가 이 동작을 정상으로 고정하고 있어, 로더 계약과 함수 계약이 서로 다른 범위를 쓴다는 사실이 테스트로 굳어 있다.
2. **[버그 의심 · VERIFIED] 모듈 머리말이 없앤 규칙을 여전히 설명한다.** 머리말은 "**축소: 상수상관 타깃, 강도 δ = 0.5 (선언값).** Ledoit-Wolf(2004) 의 해석적 최적 강도를 쓰지 않는 이유는 둘이다" 와 "유사 국면 = 테마 EW 지수가 직전 고점 대비 −50% 에 처음 도달한 시점부터 … 낙폭 50% 는 L1 이 테마를 스코어보드 상단에 올리는 바로 그 조건" 을 적는다. 코드는 `SHRINK_DELTA: float | None = None`(표본 추정)이고, 유사 국면의 임계는 호출자가 넘기는 현재 낙폭이다. 같은 파일 아래쪽 주석(2026-08-26·08-28)과 정반대라, 머리말만 읽은 사람은 폐기된 규칙을 현행으로 안다. `RegimeEpisode.entry_date` 주석 `# −50% 최초 도달일` 도 같다.
3. **[개선 · VERIFIED] 테마 경로에서 `shrink_n_obs` 가 떨어진다.** `map_theme_cov_to_stocks` 는 새 `CovarianceResult` 를 만들며 `shrink_n_obs` 를 넘기지 않아 기본값 `None` 이 된다. δ 추정의 T 를 적는 note 는 `*theme_cov.notes` 로 살아남지만 구조화 필드는 사라진다. `run.PortfolioResult.diagnostics()` 의 `covariance` 블록도 이 필드를 싣지 않으므로, "T 가 작아 δ 가 1 로 붙었다" 는 2026-08-26 리뷰의 관측 대상이 기계가 읽을 수 있는 형태로는 남지 않는다.
4. **[위험 · SUSPECTED] 패널 캐시를 수정 시각으로만 고른다.** `_latest_panel_path` 는 `l1_panel_*.parquet` 중 mtime 이 가장 최근인 파일을 고르고, 그 패널이 어느 스토어 기준일·유니버스 지문에서 왔는지 확인하지 않는다. 다른 실험(예: 다른 `--asof` 로 돌린 `msa scan`)이 캐시를 덮어쓰면 L5 의 `Σ`·`L_i` 가 경고 없이 그 패널을 쓴다. 공분산 `window` 가 진단에 남으므로 사후 추적은 된다.
5. **[개선 · VERIFIED] 결측일 0 채움은 변동성과 낙폭을 낮추는 방향이다.** `monthly_returns`·`index_level` 의 `fillna(0.0)` 은 모듈이 스스로 밝히듯 "그날 안 움직였다" 로 들어가 `σ` 와 과거 낙폭을 줄인다. 동작을 바꾸지 않고 세어서 경고하는 것이 §1·§2 에 맞는 처리이고, `run` 이 메운 일수를 계획서 경고에 싣는다. 방향(과소 추정)이 경고 문구에 명시돼 있다는 점도 좋다.
6. **[좋은 점 · VERIFIED] Ledoit-Wolf δ̂* 구현이 논문 식과 맞는다.** `π̂ = Σ (1/T)Σ_t (y_i y_j − s_ij)²` 를 `(y2.T @ y2)/t − 2·(xc.T @ xc)/t·s + s²` 로 전개했고, 비대각 ρ̂ 의 계수 `sqrt(s_jj/s_ii)·θ_ii,ij + sqrt(s_ii/s_jj)·θ_jj,ij` 를 `ratio * theta_ii.T + ratio.T * theta_ii` 로 맞게 배치했다. 표본 공분산이 `ddof=1` 인 데서 오는 O(1/T) 차이는 있지만 결과를 바꿀 크기가 아니다. T < 3·γ = 0 같은 퇴화 입력은 0 을 돌려준다.
7. **[좋은 점 · VERIFIED] δ 추정의 T 를 따로 센다.** 표본 공분산은 쌍별(`min_periods`)이고 δ 추정은 완전한 행만 쓴다는 차이를 `shrink_n_obs` 와 note 로 적고, T 가 최소 길이보다 작으면 "Σ 는 그대로 쓰되 이 사실을 보고 판단하라" 를 남긴다.
8. **[좋은 점 · VERIFIED] 이력 없음과 지금 고점을 구분한다.** `scenario_losses_for_themes` 는 `entry_dd is None` 이면 과거 항 탐색을 돌리지 않는다. 예전 `entry_dd or 0.0` 이 둘을 뭉개 이력 없는 테마에도 `max_loss` 가 나오던 문제를 주석과 함께 고쳤다.

## 테스트

- `tests/test_l5_portfolio.py`: ENB 항등식 3종, 상수상관 축소, 테마 공분산 이력 요구, 사상(`idio`), 유사 국면 에피소드·벡터화 일치·진행 중 에피소드, `L_i` 두 항·사례 항 0 자르기·기준점 없음·케이스 없음 표시, `test_optimal_shrinkage_is_estimated_not_declared`, `test_shrinkage_degenerate_inputs_do_not_shrink`.
- `tests/test_static_l5_risk.py`(17개): `current_drawdown`, `further_loss_from`(고점·중간·자르기·범위 밖), `filled_gap_days`, `index_level`, `monthly_returns`, δ 범위, 퇴화 크기, 0 분산 자산, ENB 단일·0, 두 에피소드.
- **빈틈**: 낙폭 1.0 사례가 `L_i` 를 어떻게 바꾸는지(관찰 1 — 현재 테스트는 오히려 0 을 기대한다), 테마 경로의 `shrink_n_obs` 보존(관찰 3), 서로 다른 패널 캐시가 공존할 때의 선택(관찰 4).
