# src/msa/l1/blocks.py

`docs/02-cycle-state.md` §A~§F 의 6블록 지표를 계산해 **월말 × 테마 × 지표** 긴 표(`Indicators`)로 낸다.
값만 만들고 방향·블록 점수·가중합은 `scoreboard.py` 에 맡긴다 — 그래야 백테스트가 같은 지표 표로 블록·지표 단독
IC 를 잴 수 있다. 입력은 `panel.py`(일별)·`fundamentals.py`(월말)·`physical.py`(참조 시계열)이고, 축 1
(`unit_series` → `verdict_post_ss`) 판정도 여기서 만든다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `Indicators` | `@dataclass(frozen) (monthly, meta)`; `wide(col)`, `dates`, `bucket_for(date)`, `at(date)` | — | `bucket_for`: `KeyError`(첫 버킷 이전) | `l1/scan.py`, `l1/scoreboard.py`, `l1/backtest.py`, `l1/structures.py`, 테스트 |
| `compute_indicators(panel, fund, physical, themes, *, month_ends=None, compute_vcp=True)` | 전 지표 계산 | `Indicators` | 열 누락 시 `KeyError` | `l1/scan.py`(`load_or_build_indicators`), `tests/test_l1_pipeline.py` |
| `rolling_slope(y, window, min_periods=None)` | 열별 OLS 기울기(누적합 벡터화) | `DataFrame` | — | 내부, `tests/test_l1_blocks.py` |
| `own_history_pct(m, window=120, min_periods=84, z_min=36)` | 자기이력 백분위 + 짧은 이력 플래그 | `(DataFrame, DataFrame)` | — | 내부, 테스트 |
| `months_since_peak(pm, window=120, min_periods=12)` | 창 최고점 이후 개월 | `DataFrame` | — | 내부, 테스트 |
| `vcp_index_score(close, *, left=5, right=5, max_cons=4)` | 한 창 VCP 점수 | `float` | — | 테스트(참조 구현) |
| `vcp_index_matrix(P, me, *, window=252, …)` | 월말 × 테마 VCP | `DataFrame` | — | 내부, 테스트 |
| `breadth_lead_months(breadth, above, cap=12)` | 브레드스 선행 개월 | `DataFrame` | — | 내부, 테스트 |
| `axis1_verdict(cagr10, cagr5)` | `docs/04` 축 1 판정표 | `str` | — | 테스트(벡터판 `_verdicts` 의 기준) |
| 상수 `BLOCK_INDICATORS`·`TEXT_OUTPUTS`·`FLAG_OUTPUTS` | 지표 목록·문자열·플래그 열 | — | — | `l1/scan.py`, 테스트 |
| 상수 `D10Y`·`D5Y`·`M10Y`·`OWN_HIST_MIN`·`OWN_HIST_Z_MIN`·`VCP_*`·`PHYSICAL_STALE_TOL_MONTHS`·`MIN_REF_OBS` | 선언값 | — | — | 테스트(`PHYSICAL_STALE_TOL_MONTHS`·`MIN_REF_OBS`) |

## 데이터 흐름

**입력**: `ThemePanel`(`ret_ew`·`ret_cw` 누적 지수, `dv`, `n_listed`, `n_sma200`·`n_above200`·`n_nh6m`·`n_nl6m`, SPY
`close`·`dv`), `FundPanel`(`FUND_COLUMNS`, `ss10_*`·`ss5_*`, `exits_36m`·`entries_36m`), `PhysicalBundle`(테마별 참조, CPI),
`ThemeSet`(`physical_ref.kind`). 파일·DuckDB·네트워크를 직접 읽지 않는다.

**변환** (`compute_indicators`)

1. 월말 격자 `me` = `to_month_end(P).index` — 스토어 최종일이 속한 달까지(부분 월 라벨 포함). SPY 는 패널 날짜로
   `reindex().ffill()`.
2. **A** — `dd_10y = P / rolling(2520, min 252).max − 1`, `dd_real`(CPI 실질화, 월별 120개월 창), `months_since_peak`,
   `liquidity_decay = median(rel_dv, 63) / median(rel_dv, 1260)`(SPY 대비), `count_decay`(60개월 `n_listed` 변화).
3. **B** — `rv_ratio = std(63)/std(252)`, `range_compression`(126일 레인지의 5년 백분위), `decline_angle =
   slope(log P,126) − slope(log P,504)`, `volume_dryup = median(dv,21)/median(dv,252)`, `vcp_index`.
4. **C** — `mom_13612w`(월말), `above_200`, `sma200_slope`, `rs_slope`(log(P/S) 63일), `rs_trough_bounce`, 브레드스 3종,
   `breadth_lead`, `ew_vs_cw`.
5. **D** — 밸류 중앙값 5종과 그 자기이력 백분위(`own_history_pct`), `ebitda_nonpos_share`.
6. **E** — `capex_to_da_ttm`·`capex_to_da`(36개월 평균, 최소 24)·`capex_to_da_qtrs_below1`, `asset_growth`, `roic`·`roic_pct`·
   `roic_d2`, `share_change`, `net_debt_ebitda`·추세, 진입·퇴출 건수와 비율(÷ 36개월 전 `n_listed`).
7. **F** — `rev_yoy`·`rev_yoy_d2`, `ebitda_margin`(짝맞춘 분모)·`_pct`·`_d4`, `surprise_dir`·`guidance_rev` 는 NaN.
8. **축 1** (`_unit_block`) — 테마별: 선언 없음 → `not_declared`; 데이터·CPI·동일 구성원·관측 수(< 120) 중 하나라도
   안 되면 `data_missing`; `volume`/`nominal` → 외부 시리즈 CAGR(10·5년) → `verdict_post_ss = verdict_pre_ss`;
   `price` → 동일 구성원 매출 ÷ 가격 CAGR, 합산 기준 `verdict_pre_ss`, `sign_split`, `axis1_contested`, `ss_n`·`ss_coverage`·
   `ma_flag`. 참조는 `_to_panel` 이 최대 3개월 앞으로 끌어오고, 묵은 정도를 `unit_ref_lag_m` 로 남긴다.
9. 조립 — 수치 열을 `stack(future_stack=True)` 로 쌓고 플래그(bool)·텍스트 열을 붙인다.

**출력**: `Indicators(monthly: (date, theme) × [수치 지표 + TEXT_OUTPUTS + FLAG_OUTPUTS], meta)`.

**PIT (데이터 접근별)**

| 접근 | 오늘의 스캔 | 백테스트 경로 |
|---|---|---|
| 패널 가격 계열(A·B·C 전부) | t 이하 가격만 — PIT | 같음 — PIT(소급 구성원은 `panel.py` 의 알려진 한계) |
| 재무(D·E·F) | `fundamentals.py` 의 `datekey`·최초 보고분 — PIT | 같음 |
| 자기이력 백분위(`*_pct`) | PIT 재무 위의 120개월 창 — PIT 표의 "필요" 칸을 만족 | 같음 |
| 실물 참조(`unit_cagr_*`, 축 1) | 최신 정정치 + 3개월 ffill — 의도된 동작 | **기준월 라벨·정정치 그대로 — PIT 아님** (심층 1) |
| CPI(`dd_real`, `nominal` 실질화) | 같음 | **같은 문제** (단 `dd_real` 은 `SCORED` 밖) |

## 불변식·규칙

- **§1**: 창 상수(`D10Y`·`D5Y`·`M10Y`·`OWN_HIST_MIN`·`OWN_HIST_Z_MIN`·`VCP_*`)는 `docs/02` "창·지표 상수의 출처" 표가
  근거 유무를 기록한 선언값이다(`D10Y` 는 Juglar 근거, `OWN_HIST_MIN`·`D5Y`·`VCP_MIN_OBS` 는 "근거 없음" 으로 기록).
  `PHYSICAL_STALE_TOL_MONTHS = 3` 은 발표 일정에서, `MIN_REF_OBS = M10Y` 는 축 1 정의(10년 CAGR)에서 왔다. 축 1 판정
  임계(0, −2%)는 `docs/04` 표 그대로다. 모두 튜닝 대상이 아니다.
- **§2**: 짧은 이력 플래그 4종·`cpi_missing`, 축 1 `data_missing` 사유를 `unit_source` 에 남기기(관측 수 부족 포함),
  `unit_ref_lag_m` 로 묵은 참조 노출, `ss_n`·`ss_coverage`·`ma_flag` 동반, 계산하지 않는 지표를 `meta.unavailable_indicators` 로 명시.
- `docs/02` §F ⑥: 게이트·리포트의 축 1 판정은 `verdict_post_ss` 만 쓰고 `verdict_pre_ss` 는 contested 검출용이다 —
  코드가 그렇게 둘을 나눠 낸다.

## 심층 리뷰

1. **위험(PIT) · VERIFIED(코드), 크기 SUSPECTED** — `_to_panel` 은 `series.reindex(series.index.union(me)).ffill(limit=3).reindex(me)`
   로 참조값을 **기준월 월말**에 놓는다. 미국 월간 통계는 익월 중순에 발표되므로(이 파일 주석 자신이 그렇게 적는다)
   백테스트에서 월말 t 의 `unit_cagr_5y` 는 t 시점에 아직 발표되지 않은 t 월 값을 쓴다. 게다가 FRED 캐시는 빈티지가 아니라
   정정치다. `unit_cagr_5y` 는 `scoreboard.SCORED["F"]` 의 점수 지표이므로 F 블록과 S2 순위 점수에 들어간다.
   `docs/backtest-l1.md` §8 시점에는 `FRED_API_KEY` 가 없어 `unit_cagr_5y` 가 7개 테마뿐이었고 당시 수치에는 영향이 작았다.
   지금은 참조가 대폭 늘었으므로(`docs/02` "축 1 판정 0 → 23개") **다음 `msa backtest l1` 실행부터** 이 look-ahead 가
   F 블록에 들어간다. `CLAUDE.md` PIT 규약 "백테스트 경로: PIT 전부 필요, 예외 없음" 과 어긋난다. 경로를 인자로 받아
   백테스트에서는 발표 시차만큼 한 달 미루거나, 최소한 이 한계를 `docs/backtest-l1.md` 에 적어야 한다.
2. **버그 의심 · VERIFIED(코드), 영향 SUSPECTED(작음)** — `breadth_lead_months`: `ref = start_ab.where(ab, pos)` 는
   `ab` 가 참이면 런 시작(결측 아님), 거짓이면 `pos` 라서 `has_ref` 가 항상 참이다. 그리고
   `val = np.where(np.isnan(s), 0.0, …)` 이므로 **`breadth_200` 이 NaN 인 테마-월(200일 이력 구성원 0명, 상장 전 구간)도
   `breadth_lead = 0`** 이 된다. "모른다" 가 "선행 0개월" 이라는 값이 되어 C 블록 횡단면 백분위에 들어간다. 다른 C 지표가
   전부 NaN 인 비활성 테마도 C 점수(`breadth_lead` 하나의 백분위)를 받는다. 순위 점수는 풀 자격(A·B)이 없으면 NaN 이라
   영향은 C 블록 백분위의 분포에 한정된다. `breadth.isna()` 인 곳을 NaN 으로 두면 `docs/02` 의 서술과 맞는다.
3. **위험 · VERIFIED(코드), 데이터는 SUSPECTED** — `_cagr` 는 `np.sign(ratio) * np.abs(ratio) ** (1/years) − 1` 이다.
   비율이 음수이면 −100% 보다 작은 "CAGR" 이 나오고 `_verdicts` 는 그것을 `death`/`warning` 으로 읽는다. `themes.yaml`
   에는 부호가 바뀔 수 있는 흐름 변수(`US_OFFICE_NET_ABSORPTION_SF`, 순흡수 면적)가 `kind: volume` 으로 선언돼 있다.
   분모가 0 이면 `inf` 가 되어 `cycle` 로 읽힌다. 음수·0 비율을 NaN(판정 불가)으로 두지 않는 한 이런 시리즈의 축 1
   판정은 산술의 산물이다.
4. **위험 · VERIFIED(문서화된 미해결)** — `_block_a`: `P / P.rolling(D10Y, min_periods=252).max() − 1.0`. `docs/02`
   "진짜 문제는 창 길이가 아니라 `min_periods`" 절이 이미 적은 대로, 이력이 1년만 있어도 "10년 낙폭" 이 나오고
   `range_compression` 과 달리 `short_hist` 플래그가 없다. 짧은 이력 테마의 A 백분위가 체계적으로 낮아져 풀 자격에서
   떨어지는 편향일 수 있다. 문서는 "실측은 아직 안 했다" 고 적는다 — 값을 바꾸지 말고 플래그부터 붙일 일이다.
5. **개선 · VERIFIED(잠재)** — `rolling_slope` 는 x 축을 항상 `0..window−1` 로 놓는 닫힌 식인데 `min_periods` 인자를
   받는다. `min_periods < window` 로 부르면 관측이 덜 찬 창에서 잘못된 기울기를 낸다. 현재 호출자는 전부 기본값
   (`mp = window`)이라 결함이 드러나지 않는다. 인자를 없애거나 `min_periods != window` 를 거부하면 된다.
6. **개선 · VERIFIED** — `_block_e` 의 `t_eff = (taxexp_ttm_sum / pretax).clip(0, 0.4).fillna(0.21)` 은 분자·분모가
   `fundamentals._AGG_SQL` 에서 짝을 맞추지 않은 합이다(그 파일 리뷰 심층 2). 같은 모듈의 `ebitda_margin` 은 2026-08 에
   짝맞춘 분모(`revenue_for_ebitda_ss`)로 고쳤는데 세율은 그대로다.
7. **좋은 점 · VERIFIED** — `capex_to_da_qtrs_below1` 은 결측 달이 연속을 끊지도 늘리지도 않게(`broken = ratio_ttm >= 1.0`)
   고쳐져 있고, `_unit_block` 은 `unit_source` 를 **모든 강등을 거친 뒤에** 적는다. 관측 수 120 미만 시리즈를 `data_missing`
   으로 내리고 사유(`:관측 13 < 120`)를 남긴다. 2026-08-25 의 "조용히 죽은 두 테마" 를 구조적으로 막는다.
8. **좋은 점 · VERIFIED** — `Indicators.bucket_for` 가 과거 `--asof` 에 미래 월말을 돌려주던 결함(최대 4주 미래)을
   "부분 버킷은 격자의 마지막 라벨일 때만" 으로 막았고, 그 선택지와 근거를 docstring 에 남겼다.

## 테스트

- `tests/test_l1_blocks.py`: `rolling_slope`(polyfit 대조), `own_history_pct`(짧은 이력·erf 1 ulp), `months_since_peak`,
  `breadth_lead_months`(구 구현 이중 루프 대조), `axis1_verdict`·`_verdicts`, VCP(벤더·행렬·실제 패널 `@data`),
  `bucket_for` 3종, `_to_panel`·`_ref_lag_months`(시차 참조가 마지막 버킷에 닿는지), 짧은 참조 강등.
- `tests/test_l1_pipeline.py::test_pipeline_shapes_flags_and_weights` 등 — 합성 패널로 `compute_indicators` 전체.
- 공백: 백테스트 경로의 발표 시차(심층 1)를 단언하는 테스트가 없다. `breadth_lead` 가 브레드스 결측에서 0 을 내는 것은
  `test_breadth_lead_matches_double_loop` 가 결측 구간(`breadth.iloc[:30, 0] = np.nan`)을 넣고 구 구현과 `check_exact`
  로 대조하므로 오히려 그 동작이 굳어 있다 — 결측이면 NaN 이어야 한다는 단언은 없다. 음수·0 비율의 `_cagr`, `price` 폴백의
  `sign_split`·`axis1_contested` 산출, `t_eff` 의 짝맞춤도 테스트가 없다.
