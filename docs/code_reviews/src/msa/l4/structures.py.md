# src/msa/l4/structures.py

`docs/15-l4-selection-structure-preregistration.md` 를 집행하는 L4 선정 구조 비교다(`msa backtest l4-structures`). 같은 적격 풀에서 후보 넷(B0 현행 바벨 · B1 PIT 시총 상위 3 · B2 `t_pct` 상위 3 · B3 적격 전부)을 고르고, 테마 EW 지수 대비 초과수익의 차(`X − B3`, `B0 − B1`, `B0 − B2`)를 12개월 블록 부트스트랩 CI 로 판정한다.
2026-08 실행에서 "아무도 B3 를 이기지 못했다" 가 나왔고, `docs/15` §5 의 사전 조치에 따라 L4 선정 규칙이 폐기됐다. 기계는 새로 만들지 않고 `backtest.py` 의 패널 캐시·전진 수익률·집계와 `l1.backtest` 의 통계를 재사용한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `count_trials` | `()` | 시도 수 dict(458 + 66 + 26 = 550) | — | `run_structures_frames`, `write_outputs`, `tests/test_l4_structures.py` |
| `monthly_mcap` | `(store, tickers, dates)` | 월말 PIT 시총(date × ticker) | `StoreError`(0행) | `run_structures` |
| `select_b0` | `(tickers, s_pct, t_pct, marginal)` | `barbell.Barbell` | — | `theme_month_selection`, 테스트 |
| `select_b1` | `(tickers, mcap)` | 시총 상위 K ticker | — | `theme_month_selection`, 테스트 |
| `select_b2` | `(tickers, t_pct)` | `t_pct` 상위 K ticker | — | `theme_month_selection`, 테스트 |
| `select_b3` | `(tickers)` | 전부 | — | `theme_month_selection`, 테스트 |
| `ThemeMonthSelection` | frozen dataclass(`excess, mortality, composition, turnover, counts`) | — | — | 이 파일, 테스트 |
| `theme_month_selection` | `(panel, fwd, mcap, *, horizons, min_n=20)` | `ThemeMonthSelection` | — | `run_structures_frames`, 테스트 |
| `pairwise_theme_month` | `(excess)` | 테마-월 단위 차 긴 표 | — | `run_structures_frames`, 테스트 |
| `overfitting_summary` | `(level_monthly, pair_monthly, trials, *, pbo_max_splits)` | DSR·PBO dict | — | `run_structures_frames`, 테스트 |
| `verdict` | `(level_summary, pair_summary, overfit)` | 주·부 판정 dict | — | `run_structures_frames`, 테스트 |
| `L4StructureResult` | frozen dataclass | — | — | `cli.py`, 테스트 |
| `run_structures_frames` | `(panel, fwd, mcap, *, horizons, pbo_max_splits)` | `L4StructureResult` | — | `run_structures`, 테스트 |
| `render_report` | `(res)` | 리포트 문자열 | — | `cli.py`, `write_outputs` |
| `run_structures` | `(*, out_root=None, cache_root=None, write=True, force=False, jobs=None, themes_filter=None, max_months=None, progress=True)` | `L4StructureResult` | `StoreError` | `cli.py`, `tests/test_pipeline_run.py`(참조) |
| `write_outputs` | `(res, out_dir)` | 경로 | — | `run_structures` |
| 상수 | `CANDIDATES`, `K = 3`, `CANDIDATE_LABELS`, `PAIRS`, `PAIR_NAMES`, `PRIMARY_PAIRS`, `SECONDARY_PAIRS`, `N_TRIALS_L4 = 458`, `SHORTFALL_REASONS`, `LIMITATIONS` | — | — | 테스트 |

## 데이터 흐름

모든 접근이 **백테스트 경로**다.

### 입력

| 출처 | 내용 | PIT |
|---|---|---|
| 캐시 `state/backtests/l4/<store_end>/cache/*.panel.parquet` | `backtest.theme_panel` 이 만든 특성 패널(`eligible`, `s_pct`, `t_pct`, `tp_marginal_producer` 등) | 패널 자체가 asof 별 `build_features`(PIT). 캐시가 없거나 코드 지문이 바뀌면 `collect_panels` 가 다시 만든다 |
| `prices` (`backtest.monthly_close`) | 월말 조정 종가 | 끝점 |
| `actions` (`backtest.death_months`) | 사망 달 | `(t, t+h]` |
| `prices.mcap` (`monthly_mcap`) | `last_day(date)` 별 `arg_max(mcap, date)` → 격자에 맞춰 `ffill` | **PIT** — 그 달 마지막 non-null 이하. `Store.latest_mcap()` 은 PIT 가 아니라 쓰지 않는다(§2.2) |
| `state/cache/rs_universe_*.parquet` | 패널을 새로 만들 때만 | asof 키 |

### 변환

1. `run_structures`: `backtest` 와 같은 격자·테마 필터. 캐시 디렉터리를 `docs/14` 실행과 공유한다. 스모크(`--themes`·`--max-months`)는 `--force` 로 공유 캐시를 지우지 못한다. 캐시 패널이 테마 수보다 적을 때만 RS 를 미리 만든다.
2. 패널에 나온 날짜로 `grid` 를 만들고 `monthly_close`·`death_months`·`stock_forward`(`last_complete=grid[-1]`)·`monthly_mcap` 을 계산한다.
3. 테마마다 `theme_month_selection`: 호라이즌(1M + 3·6·12M)별로 풀 = `eligible ∧ 전진 수익률 있음`. 풀 < 20 이면 세고 건너뛴다. B0~B3 선정, 후보별 평균 수익 − 테마 EW(상장 구성원 중 전진 수익률 있는 전부). 관문 호라이즌(12M)에서만 계수·B0 구성·회전율·사망률을 적는다.
4. `pairwise_theme_month`: 테마-월에서 먼저 차를 만든다(짝 맞춤).
5. `backtest.theme_equal_weight` → `l1.backtest._summarize` → `overfitting_summary`(DSR 선언 4·전 시도, PBO 열 = 4 후보 1M·12M) → `verdict`.

### 출력

`state/backtests/l4-structures/<store_end>[-smoke]/` 의 `report.txt`, `verdict.json`, `overfitting.json`, `exclusions.json`, `meta.json`, `trials.json`, `spread_summary.csv`(수준), `spread_timeseries.csv`, `pairwise.csv`, `pairwise_timeseries.csv`, `theme_month.csv`, `mortality_summary.csv`, `turnover_summary.csv`, `b0_composition.csv`.

## 불변식·규칙

- **§1**: 후보 목록(`CANDIDATES`)·쌍(`PAIRS`)·K 가 닫혀 있고, B0 는 `barbell.classify` 를 그대로 부른다(규칙의 정본이 하나). 리포트 마지막 줄이 "후보를 추가하거나 K·ANCHOR_S_MIN·TORQUE_S_EXCLUDE_LE·축 가중치를 옮기지 않는다" 를 적는다. `count_trials` 는 문서 식 위에 실제로 들여다본 칸(회전율 8·1M 수준 8·1M 차 10)을 더한다.
- **§2**: 풀 < 20 테마-월, 전진 수익률 없는 적격 종목, PIT 시총 결측(B1 만 영향), `t_pct` NaN(B2 만 영향), 후보별 K 미달·0개, B0 미달 사유를 전부 센다. 결측 시총을 대용값으로 메우지 않는다. NaN CI 는 `undetermined` 이고, 관문 셀이 비거나 NaN 이면 `nobody_beats_b3` 가 켜지지 않는다.
- **§4**: 결정론. `_order_desc` 가 값 ↓ → ticker ↑ 로 정렬한다.
- **§7**: 리포트가 "선정 규칙의 예측력이지 전략의 수익률이 아니다" 를 적고 `LIMITATIONS` 일곱 문장을 싣는다.
- **PIT**: B1 의 시총을 `asof` 이하 마지막 non-null 로 제한한 것이 이 모듈 고유의 PIT 처리다.

## 심층 리뷰

1. **위험 · SUSPECTED — 전진 수익률 격자를 패널 날짜에서 만든다.**
   `grid = pd.DatetimeIndex(sorted(pd.to_datetime(panel["date"]).unique()))` 로 만든 인덱스를 `stock_forward` 에 넘긴다. `stock_forward` 는 행 위치로 `shift(-h)` 하므로, 모든 테마가 실패해 패널에 없는 달이 격자 중간에 있으면 그 이후 호라이즌이 실제 h 개월이 아니게 된다. `backtest.run_backtest` 는 같은 자리에서 전체 `dates` 격자를 쓰므로 두 모듈의 처리가 다르다. 실패 달은 보통 격자 앞쪽(SPY 달력 부족)에 몰려 있어 실제 발생 가능성은 낮다. `grid` 대신 `dates`(또는 `month_grid(grid[0], grid[-1])`)를 쓰면 전제가 코드로 보장된다.
2. **위험 · VERIFIED — 캐시 패널의 `eligible` 은 패널을 만든 시점의 하드 제외 규칙을 담는다.**
   모듈 docstring 은 "네 후보 전부 하드 제외(E1~E5)를 먼저 적용" 이라고 쓰지만, 지금 패널을 새로 만들면 `axes.hard_filter_flags` 가 E1·E2 만 자르므로 적격 풀에 E3~E6 종목이 들어온다. 캐시 키의 코드 지문 덕분에 낡은 패널과 섞이지는 않는다. 그러나 재실행 결과는 2026-08 판정과 다른 풀 위의 수치가 되고, docstring 과 `meta.json` 은 그 차이를 말하지 않는다. 확정된 사전 등록의 재현성 관점에서 "어느 하드 제외 규칙으로 만든 패널인가" 를 `meta.json` 에 적는 것이 개선 방향이다.
3. **개선 · VERIFIED — 리포트의 시도 수 설명이 `diff_1m` 을 빠뜨린다.**
   `count_trials` 는 `"added_beyond_docs15": turnover + level_1m + diff_1m` 이고 docstring 도 세 항목을 설명한다. 그러나 `_overfit_lines` 는 "(회전율 … ; 1M 수준 … — …)" 두 항목만 풀어 쓰고 합계는 세 항목 합으로 찍는다. 합계와 설명이 어긋나 읽는 사람이 10칸의 출처를 찾을 수 없다. 같은 줄의 "524 는 하한이고" 도 고정 문자열이라 `docs15_declared_total` 이 바뀌면 틀린다.
4. **개선 · VERIFIED — `monthly_mcap` 의 `ffill` 에 기한이 없다.**
   `out.reindex(index=idx).ffill()` 은 `prices.mcap` 보고가 끊긴 종목의 마지막 시총을 무기한 끌고 온다. 미래 정보는 아니다(PIT 를 지킨다). 다만 시총 보고가 몇 년 끊긴 채 거래되는 종목이 그 옛 시총으로 B1 상위 3 에 들 수 있다. `features.price_features` 가 "몇 달 전 값을 오늘 값인 척 쓰면 더 나쁘다" 며 같은 상황을 결측으로 둔 것과 태도가 다르다. 또 0 이하 시총을 결측으로 바꾸지 않는다(`features` 와 다른 처리). 상위 3 선정이라 0 은 아래로 가서 실제 영향은 작다.
5. **좋은 점 · VERIFIED** — 풀 정의(적격 ∧ 전진 수익률 있음)를 네 후보가 공유하고 그 수를 센다. 짝 비교를 테마-월에서 먼저 만들어 "한쪽만 있는 달" 이 평균에 섞이지 않게 했다(`pairwise_theme_month`). 한쪽이 빈 달은 NaN 이 되고 `n_months_dropped` 로 드러난다.
6. **좋은 점 · VERIFIED** — `verdict` 가 "못 쟀다" 와 "졌다" 를 구분한다. `nobody_beats_b3 = bool(measured) and len(measured) == len(primary) and not beat` 이라 관문 셀이 하나라도 비면 폐기 조치가 발동하지 않는다. 스모크 실행은 판정 문자열을 덮어써서 줄인 표본으로 조치가 읽히지 않게 한다.
7. **좋은 점 · VERIFIED** — 0 나눗셈 방어: `ew` 는 `n_base > 0` 일 때만, 회전율은 `if den`, 사망률은 관측이 하나라도 있을 때만 `nanmean`, B0 의 `anchor_share` 는 `Barbell` 이 NaN 처리. NaN `t_pct`·시총은 선정 전에 걸러 낸다(`select_b1`·`select_b2`).

## 테스트

- `tests/test_l4_structures.py` (20개): 선언 상수, 시도 수 정산, B0 = `classify(top=K)`, B0 임계, B0 미달 계수, B1 시총 상위·결측 제외, B2, B3, 같은 풀에서 출발, n<20 계수, 시총 결측이 B1 만 줄임, 테마 EW 기준 초과, 단측 세 칸, NaN CI → `undetermined`, NaN 이 폐기 조치를 켜지 않음, 차의 CI 하한으로 주 판정, 부 판정 이름, 테마-월 단위 차, 종단 실행, 빈 관문 셀.
- `tests/test_pipeline_run.py` 가 `run_structures` 를 참조한다.
- 공백:
  - `monthly_mcap` 은 스토어 질의라 단위 테스트가 없다(ffill 기한·0 시총 처리, 심층 리뷰 4).
  - 패널 날짜에 구멍이 있는 경우의 `run_structures` 격자 처리 테스트가 없다(심층 리뷰 1).
  - `render_report` 의 시도 수 설명 문구 테스트가 없다(심층 리뷰 3).
