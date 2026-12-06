# src/msa/l4/backtest.py

`docs/14-l4-backtest-preregistration.md` 를 집행하는 L4 백테스트다(`msa backtest l4`). 1998-01 부터 월말마다 테마별로 `build_features` → 하드 제외 → `axes.score` 를 다시 돌려 특성 패널을 만들고, 테마 내 rank-IC(Q1·Q2·Q4), 상위3−하위3 스프레드, 하드 필터의 제외군−통과군 차(Q3), 유효 표본, DSR·PBO 를 낸다.
재는 것은 스코어의 예측력이지 전략 수익률이 아니다(`CLAUDE.md` §7). 2026-08 실행 결과(Q1 FAIL)가 L4 선정 규칙 폐기의 근거였다. `structures.py` 가 이 모듈의 패널 캐시·전진 수익률·집계 함수를 재사용한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `count_trials` | `()` | 시도 수 dict(현행 E=6 → 482) | — | `run_backtest_frames`, `write_outputs`, `tests/test_l4_backtest.py` |
| `month_grid` | `(start, end)` | 달력 월말 `DatetimeIndex`(`freq="ME"`) | — | `run_backtest`, `structures.run_structures` |
| `month_panel` | `(fs)` | `(패널 행, 계수 dict)` | `AssertionError`(특성 열 누락) | `theme_panel`, 테스트 |
| `theme_panel` | `(store, themes, membership, theme_id, dates, *, cache_dir=None)` | `(panel, counts)` | `build_features` 의 `StoreError·ValueError·KeyError` 는 잡아서 센다. 그 밖은 전파 | `_worker_theme` |
| `prewarm_rs_cache` | `(store, dates, *, progress=True)` | 만든 달 수 | 위 세 예외는 로그 후 건너뜀 | `run_backtest`, `structures.run_structures` |
| `default_jobs` | `()` | `min(14, cpu−2)` | — | `run_backtest`, `structures` |
| `collect_panels` | `(theme_ids, dates, *, db_path, state_dir, themes_path=None, cache_dir=None, jobs=1, progress=True)` | `(panel_all, counts_all)` | 워커 예외 전파 | `run_backtest`, `structures.run_structures` |
| `StockForward` | frozen dataclass(`raw, raw_d1, death, valid, last_complete, exclusions`) | — | — | `structures.py`, 테스트 |
| `monthly_close` | `(store, tickers)` | 월말(`last_day`) 조정 종가 표 | `StoreError`(0행) | `run_backtest`, `structures` |
| `death_months` | `(store, tickers, index)` | 파산·규제폐지 달 bool 표 | — | `run_backtest`, `structures` |
| `stock_forward` | `(close, deaths, horizons, *, last_complete)` | `StockForward` | — | `run_backtest`, `structures`, 테스트 |
| `ThemeMonthFrames` | frozen dataclass(`ic, indicator_ic, spread, filters`) | — | — | 이 파일 |
| `theme_month_metrics` | `(panel, fwd, *, horizons, min_n=20, k=3)` | `ThemeMonthFrames` | — | `run_backtest_frames`, 테스트 |
| `theme_equal_weight` | `(df, keys, value, *, partition=None)` | 테마 동일가중 월별 시계열 | — | `run_backtest_frames`, `structures.run_structures_frames`, 테스트 |
| `effective_sample` | `(ic_theme_month, close, panel, *, horizon=12, variant="rank_score", min_months=60)` | dict | — | `run_backtest_frames`, 테스트 |
| `overfitting_summary` | `(ic_monthly, spread_monthly, trials, *, pbo_max_splits)` | DSR·PBO dict | — | `run_backtest_frames` |
| `verdict` | `(ic_summary, filters_summary, overfit)` | Q1·Q2·Q3 판정 dict | — | `run_backtest_frames`, 테스트 |
| `L4BacktestResult` | frozen dataclass | — | — | `cli.py`, 테스트 |
| `run_backtest_frames` | `(panel, counts, fwd, close, classes, *, horizons, pbo_max_splits)` | `L4BacktestResult` | — | `run_backtest`, 테스트 |
| `indicator_missing` | `(panel)` | 지표 결측률·T/M 입력 수 분포 | — | `exclusions_summary` |
| `pit_vintage_check` | `(store)` | 재보고 빈티지 유무 | `StoreError` | `run_backtest` |
| `exclusions_summary` | `(counts, ic_tm, fwd, panel=None)` | 제외 집계 dict | — | `run_backtest_frames` |
| `render_report` | `(res)` | 리포트 문자열 | — | `cli.py`, `write_outputs` |
| `run_backtest` | `(*, out_root=None, write=True, force=False, jobs=None, themes_filter=None, max_months=None, progress=True)` | `L4BacktestResult` | `StoreError`(백테스트 스토어 아님·패널 빈 경우 등) | `cli.py` |
| `write_outputs` | `(res, out_dir)` | 경로 | — | `run_backtest` |
| 상수 | `MIN_STOCKS_XS`(20), `SPREAD_K`(3), `GRID_START`(1998-01-31), `VARIANTS`, `VARIANT_COLUMN`, `INDICATORS`(15), `DEATH_ACTIONS`, `RETURN_BASES`, `MIN_MEMBERS_POSSIBLE`, `LIMITATIONS`, `PANEL_CODE_MODULES`, `PANEL_COLUMNS`, `COUNT_COLUMNS` | — | — | `structures.py`, 테스트 |

`_matrices` 는 밑줄이지만 `structures.py` 가 import 한다.

## 데이터 흐름

모든 접근이 **백테스트 경로**이고 PIT 가 전부 필요하다(`docs/rules.md` PIT 표 첫 행).

### 입력

| 출처 | 내용 | PIT |
|---|---|---|
| `require_backtest_store(p.duckdb)` | 백테스트용 스토어 확인 | — |
| `membership_from_store` | 폐지 포함 구성원(`docs/14` §3.3) | 테마 배정은 오늘의 `industry` 소급(고칠 수 없는 한계, `LIMITATIONS` 둘째 줄) |
| `build_features(..., asof=d, allow_fetch=False)` | 월말마다 특성 표 | 재무 `datekey ≤ d` · 최초 보고분, 가격 `≤ d`, RS 는 `d` 의 SPY 달력 기준 |
| `prices` (`monthly_close`) | `last_day(date)` 별 마지막 `close`(조정) | 전진 수익률의 끝점. `t` 시점 값은 `t` 이하 |
| `actions` (`death_months`) | `bankruptcyliquidation`·`regulatorydelisting` 의 달 | `(t, t+h]` 구간에만 쓰인다 |
| `fundamentals` (`pit_vintage_check`) | `(ticker, calendardate)` 당 `datekey` 수 | 진단 |
| 캐시 `state/backtests/l4/<store_end>/cache/<theme>__<첫달>__<끝달>__<달수>__<코드지문>.{panel,counts}.parquet` | 테마 패널 | 지문이 `PANEL_CODE_MODULES` 11개 모듈을 덮는다 |
| `state/cache/rs_universe_*.parquet` | RS 메모(`prewarm_rs_cache`) | asof 키 |
| 환경변수 | 워커가 `MSA_STATE` 를 설정 | — |

### 변환

1. `run_backtest`: 마지막 완결 월말까지 `month_grid`. 구성원 20 미만 테마는 격자를 돌지 않고 `themes_skipped` 로 기록.
2. `prewarm_rs_cache` → `collect_panels`(테마 단위 프로세스 병렬) → `theme_panel` → 월마다 `build_features` → `month_panel`: 상장 → `axes.hard_filter_flags` → 적격 표에 `axes.score` 와 `axes.timing_components` → 패널 행(`eligible`, 사유 코드, `composite`·축 백분위, 15개 지표).
3. `monthly_close`(전체 격자에 reindex) · `death_months` → `stock_forward`: 동결 규칙(`ffill` 후 `shift(-h)`), 끝점이 `last_complete` 를 넘으면 NaN, D1 은 `(t,t+h]` 사망이면 −100%.
4. `run_backtest_frames`: 테마별 `theme_month_metrics` — 적격 집합에서 변형·지표별 Spearman(n≥20만), 테마 EW 초과의 상위3−하위3, 사유별 제외군−통과군(초과수익 기본·D1, 사망률). 1M 은 스프레드(PBO 입력)에만.
5. `theme_equal_weight` 로 테마 동일가중 월별 시계열 → `l1.backtest._summarize`(12개월 블록 부트스트랩 2000회·시드 0) → `overfitting_summary` → `verdict` → `effective_sample` → `exclusions_summary`.

### 출력

`state/backtests/l4/<store_end>[-smoke]/` 의 `ic_summary.csv`·`ic_timeseries.csv`·`ic_theme_month.csv`·`ic_indicator*.csv`·`spread*.csv`·`filters*.csv`·`theme_month_counts.csv`·`verdict.json`·`overfitting.json`·`exclusions.json`·`effective_sample.json`·`meta.json`·`trials.json`·`report.txt`.

## 불변식·규칙

- **§1**: 상수와 합격 기준이 전부 `docs/14` 에서 왔고 절 번호가 붙어 있다. 리포트 마지막 줄이 "이 수치로 축 가중치·하드 임계를 옮기지 않는다" 를 적는다. Q2·Q4 는 진단으로만 싣는다.
- **§2**: `build_features` 실패 달을 `error` 로 세고, n<20 테마-월을 행으로 남기며(`theme_equal_weight` 가 빈 달을 NaN 행으로 복원해 `n_months_dropped` 가 실제로 센다), 끝점 미완결·동결·D1 적용 수를 `exclusions.json` 에 싣는다. 한 행도 못 만든 테마는 캐시하지 않는다. NaN CI 를 `fail`·`indistinguishable` 로 접지 않고 `undetermined` 로 둔다(`verdict`, `_works`).
- **§7**: 리포트 머리가 "스코어의 예측력이지 전략 수익률이 아니다" 를 적고, 수익률 수치는 초과수익 **차**와 IC 뿐이다.
- **PIT**: `build_features` 를 `asof=d` 로 부르는 것이 전부이고 새 규약을 만들지 않는다(`docs/14` §3.2). `pit_vintage_check` 가 재보고 빈티지 부재(최초 보고분 규칙이 무연산일 가능성)를 세어 한계로 싣는다. 생존 편향은 폐지 포함 구성원과 asof 별 상장 판정으로 막는다.

## 심층 리뷰

1. **버그 의심 · VERIFIED — 리포트가 E2 를 "미적용" 으로 찍어 E2 제외 수를 숨긴다.**
   `_exclusion_lines` 의 `unapplied = set(axes.FILTER_UNAPPLIED_CODES) | set(axes.SURVIVAL_UNJUDGED_CODES)` 는 `{E2, E3, E4, E5, E6}` 이고, `f"{c} 미적용" if c in unapplied else f"{c} {sm.get(f'n_{c}', 0):,}"` 가 E2 에 숫자 대신 "미적용" 을 찍는다. 그러나 `axes.hard_filter_flags` 의 E2 는 비금융 종목을 여전히 자른다. `FILTER_UNAPPLIED_CODES` 는 "일부 업종에서 미적용" 이라는 뜻이지 "자르지 않음" 이 아니다. `_filter_table` 도 같은 집합으로 E2 행에 "**미적용** (자르지 않는다)" 를 붙여 Q3 판정 행을 잘못 꾸민다. 주석이 고치려던 "0 종목 탈락과 걸지 않음의 혼동" 이 E2 에서는 반대 방향으로 생긴다. `CLAUDE.md` §2 관점에서 제외 계수가 리포트에서 사라진다.
2. **위험 · VERIFIED — `LIMITATIONS`·`_filter_table` 머리·docstring 이 2026-08-26 이전 판을 서술한다.**
   `LIMITATIONS` 의 "`maturity_wall` 은 24m 이 아니라 12m 대용이다 — E3 의 제외군이 설계보다 작다" 는 E3 가 아무도 자르지 않는 지금과 맞지 않다. 모듈 docstring 표의 "필터 | E1~E6 사유별 …" 과 `_filter_table` 머리의 "E4·E5 는 수치만" 도 E6 을 빠뜨리거나 현재 마스크와 다르다. 이 문장들은 `meta.json` 과 `report.txt` 에 그대로 실린다. 다음 실행부터 E3~E6 의 Q3 칸은 제외군 관측 0 이라 `not_applicable`/`not_judged` 가 되는데, 한계 문장은 여전히 E3 가 작동한다고 말한다.
3. **위험 · VERIFIED — `count_trials` 가 마스크가 상수 `False` 인 사유까지 센다.**
   `e = len(axes.HARD_REASON_CODES)` 는 6 이지만 실제로 제외군이 생길 수 있는 사유는 E1·E2 둘이다. 482 에는 E3~E6 네 사유가 `per_window` 의 `e×h×2` 항과 D1 의 `e×h×w×2` 항으로 들어간 칸, 즉 4 × (3×2×2 + 3×2×2) = 96 칸이 포함되고, 이 칸들은 제외군이 없어 비어 있다. 시도 수를 부풀리는 쪽이라 DSR 에 보수적이고, docstring 이 "하한" 이라고 했으므로 규칙 위반은 아니다. 다만 숫자의 의미("이 리포트가 본 칸")가 실제와 어긋난다는 점을 리포트에 적을 필요가 있다.
4. **위험 · SUSPECTED — `stock_forward` 는 행 위치로 `shift(-h)` 하므로 입력 인덱스가 연속 월이어야 한다.**
   `exact = close.shift(-h)`·`frozen = filled.shift(-h)`·`dcum.shift(-h)` 는 행 단위이고, `end_ok` 만 달력(`idx + MonthEnd(h)`)으로 계산한다. `run_backtest` 는 `monthly_close(...).reindex(index=dates)` 로 전체 격자를 넘기므로 안전하다. 그러나 함수 자체는 이 전제를 검사하지 않고, `structures.run_structures` 는 **패널에 실제로 나온 날짜**(`grid = sorted(panel["date"].unique())`)를 넘긴다. 모든 테마가 실패한 달이 격자 중간에 생기면 그 뒤의 호라이즌이 한 달씩 밀린다. 인덱스가 `freq="ME"` 로 연속인지 확인하는 가드가 개선 방향이다.
5. **위험 · VERIFIED — `theme_panel` 이 `ZeroDivisionError` 를 잡지 않는다.**
   `except (StoreError, ValueError, KeyError)` 만 센다. `features.price_beta_hist` 는 참조가 저점이 0 이면 `ZeroDivisionError` 를 던질 수 있고(그 파일 리뷰 3), 그러면 해당 테마 워커가 죽고 `pool.map` 이 실행 전체를 중단한다. 조용한 절단은 아니지만(예외가 전파된다), 한 테마의 데이터 사정이 몇 시간짜리 실행을 끝낸다.
6. **개선 · VERIFIED — 스프레드의 동률 처리가 ticker 가 아니라 패널 등장 순서다.**
   `order = np.argsort(-S[i][pair], kind="stable")` 는 같은 점수에서 `_matrices` 의 `tickers = list(dict.fromkeys(panel["ticker"]))` 순서를 따른다. 결정론이긴 하지만 `axes.score` 의 "티커 ↑" 타이브레이커와 다르다. 백분위 동률이 흔한 소표본 테마에서 상위3·하위3 의 구성원이 캐시 행 순서에 의존한다.
7. **좋은 점 · VERIFIED** — 패널 캐시 키에 `code_fingerprint(*PANEL_CODE_MODULES)` 가 들어가고, `msa.data.pit`·`msa.l1.scoreboard`·`msa.vendor.*` 처럼 import 를 따라가지 않으면 놓칠 모듈을 직접 나열했다. 2026-08-26 의 E3~E6 마스크 변경 후에는 캐시가 자동으로 무효화된다. 실패한 테마를 캐시하지 않는 처리도 일시 오류를 영구화하지 않는다.
8. **좋은 점 · VERIFIED** — 0 나눗셈과 NaN 이 행렬 연산 전반에서 방어된다(`_group_mean` 의 `np.maximum(n, 1)` + `n > 0` 마스크, `ew` 의 같은 처리, `np.errstate`). IC 는 n≥20 이 아니면 NaN 이고, Q3 은 `n_pass_all ≥ 20 & n_ex ≥ 1 & n_pass ≥ 1` 일 때만 값을 만든다. 1M 을 스프레드에만 쓰고 IC·필터에서 걸러 "세지 않은 칸을 들여다보지 않는다" 를 지킨다.
9. **좋은 점 · VERIFIED** — 전진 수익률의 동결·D1·미완결 끝점 규칙이 `docs/14` §3.4 표와 줄 단위로 대응하고, 각 처리 건수가 `exclusions["forward"]["h{h}"]` 에 남는다.

## 테스트

- `tests/test_l4_backtest.py` (22개): 선언 상수, `count_trials` 식, 전진 수익률 동결·끝점·D1, 테마-월 IC 와 n 규칙, 테마 동일가중, 클래스 파티션, 스프레드, 필터 차와 최소 표본, Q1 관문, Q2 라벨, Q3 판정 범위, NaN CI → `undetermined`, Q3 NaN → `not_applicable`, 하드 필터 마스크 정합, M 평균, `month_panel` 배선, 합성 패널 종단 실행, 유효 표본, 캐시 키가 코드 변경에 반응, 읽을 수 없는 모듈 지문 거부.
- `tests/test_l1_backtest.py` 일부가 이 모듈의 `run_backtest_frames`·`count_trials` 를 참조한다.
- 공백:
  - `render_report` 의 `_exclusion_lines`·`_filter_table` 문구 테스트가 없다 — E2 "미적용" 오표시가 잡히지 않는다(심층 리뷰 1).
  - 격자에 구멍이 있는 `close` 로 `stock_forward` 를 부르는 테스트가 없다(심층 리뷰 4).
  - `theme_panel` 이 `build_features` 의 예외를 세는 경로(실패 달·0행 테마 미캐시)는 단위 테스트가 없다.
