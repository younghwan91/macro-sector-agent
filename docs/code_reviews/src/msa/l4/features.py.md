# src/msa/l4/features.py

L4 종목 선정의 원재료인 종목별 특성 표를 만든다. 테마 구성원 각각에 대해 S(생존)·T(토크)·M(타이밍) 축이 읽을 값을 계산하고, 임계·감점·백분위·가중합은 하지 않는다(그것은 `axes.py` 의 몫이다).
파이프라인에서는 L4 의 가장 앞단이다. `picks.run_picks`(오늘의 경로)와 `backtest.theme_panel`(백테스트 경로)이 같은 `build_features` 를 `asof` 만 바꿔 부른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `FeatureSet` | frozen dataclass(`theme, asof, store_end, frame, universe, theme_stats, inputs_unavailable`), 속성 `n_members`, `n_listed` | — | — | `picks.py`, `backtest.py`, `axes.py`(타입 주석), `tests/test_l4_axes.py`, `tests/test_l4_backtest.py`, `tests/test_l4_picks_report.py` |
| `pit_quarterly` | `(fund, asof)` | `datekey ≤ asof` · ARQ · 최초 보고분 분기 표 | `KeyError`(필수 열 없음, `msa.data.pit` 에서) | 이 파일 `build_features`, `tests/test_l4_features.py` |
| `add_ttm` | `(q, fields=TTM_FIELDS)` | `fcf_q` 와 `<field>_ttm` 이 붙은 표 | — | `build_features`, `tests/test_l4_features.py` |
| `latest_rows` | `(qt, asof)` | ticker 별 최신 분기(15개월 신선도) | — | `fundamental_features`, 테스트 |
| `dilution_3y` | `(qt, latest, *, by_tk=None)` | `shares, shares_3y_ago, dilution_3y` | `KeyError`(by_tk 에 없는 ticker) | `fundamental_features`, 테스트 |
| `regression_features` | `(qt, latest, *, by_tk=None)` | `incremental_margin, opleverage, reg_pairs` | — | `fundamental_features`, 테스트 |
| `theme_margin_history` | `(qt, asof)` | 테마 Σebitda_ttm/Σrevenue_ttm 분기 시계열 | — | `fundamental_features`, 테스트 |
| `annual_rows_for` | `(qt, ticker, latest_cd, *, by_tk=None)` | `list[AnnualRow]`(최대 4개) | — | `fundamental_features`, 테스트 |
| `fundamental_features` | `(qt, asof, mcap, *, sectors=None)` | `(DataFrame, stats dict)` | — | `build_features`, 테스트 |
| `price_beta_hist` | `(qt, ref, asof)` | `(Series, info dict)` | `ZeroDivisionError`/`ValueError` 가능(아래 심층 리뷰) | `build_features`, 테스트 |
| `load_reference_series` | `(theme, *, allow_fetch)` | `PhysicalSeries \| None` | `load_ref` 가 던지는 것 | `build_features` |
| `price_features` | `(px, asof)` | ticker 별 `PRICE_FEATURE_COLUMNS` | — | `build_features`, 테스트 |
| `vcp_base` | `(close, volume, *, left=5, right=5, max_cons=4)` | `bool` | — | `price_features`, 테스트 |
| `rs_rating_from_universe` | `(universe_rs_raw)` | 1~99 백분위 Series | — | `build_features`, 테스트 |
| `universe_rs` | `(store, trading_dates)` | 전체 유니버스 RS 원값 | `StoreError`(달력 253일 미만·0행) | `universe_rs_cached` |
| `universe_rs_cached` | `(store, trading_dates, *, asof, store_end)` | RS 원값(parquet 메모) | `StoreError` | `build_features`, `backtest.prewarm_rs_cache` |
| `build_features` | `(store, theme, membership, asof=None, *, allow_fetch=True, with_physical=True)` | `FeatureSet` | `StoreError`(구성원 0, SPY 달력 200일 미만 등) | `picks.run_picks`, `backtest.theme_panel`, `tests/test_l4_data.py` |
| 상수 | `FEATURE_COLUMNS`, `PRICE_FEATURE_COLUMNS`, `ENTRY_PRICE_FEATURE`, `LIQUIDITY_FEATURE`, `INPUTS_UNAVAILABLE`, `INPUTS_UNUSED`, `TTM_MAX_SPAN_DAYS`(300) 등 | — | — | `axes.py`(`FEATURE_COLUMNS`), `picks.py`, `pipeline/assemble.py`(`ENTRY_PRICE_FEATURE`·`LIQUIDITY_FEATURE`) |

`_trading_dates` 는 밑줄이지만 `backtest.prewarm_rs_cache` 가 import 해서 쓴다.

## 데이터 흐름

### 입력

| 출처 | 내용 | 경로 구분 |
|---|---|---|
| DuckDB `prices` (SPY) | `_trading_dates`: asof 이전 430일 SPY 종가 → 거래일 달력 | 두 경로 공통. `end=asof` 로 잘린다 |
| DuckDB `prices` (구성원) | `ticker, date, close(조정), closeunadj, volume, mcap`, asof 이전 430일 | 두 경로 공통. 가격은 개정되지 않아 PIT 구분 없음 |
| DuckDB `prices` (전체 유니버스) | `universe_rs`: asof 와 63·126·189·252 거래일 전 5개 날짜의 `close` | 두 경로 공통 |
| DuckDB `fundamentals` | `FUND_FIELDS`(revenue·ebitda·…·sharesbas), `date_column="datekey"`, `[asof−11년, asof]` | 두 경로 모두 `datekey ≤ asof` · 최초 보고분 (`CLAUDE.md` PIT 규약보다 엄격한 쪽으로 통일) |
| DuckDB `fundamentals` (distinct) | `_sf1_covered`: `dimension='ARQ' and datekey <= asof` 인 ticker | 하한 없는 질의로 `none`/`stale` 를 가른다 |
| `Membership` | `members(theme)`, `frame.is_delisted`, `meta.name/sector` | 오늘의 `tickers.industry`·`sector` 를 전 구간에 소급(백테스트 한계, `docs/14` §3.5) |
| `theme.physical_ref` → `l1.physical.load_ref` | 월말 참조가격 시계열(FRED·ETF·manual) | 백테스트는 `allow_fetch=False`. 값의 빈티지는 오늘 것 |
| `state/cache/rs_universe_<asof>_<store_end>_<fp>.parquet` | RS 메모 | 쓰기 원자적(임시 파일 + `os.replace`) |

### 변환 단계 (`build_features`)

1. `asof_ts = min(asof, store_end)`. 구성원 목록과 메타(이름·섹터)를 잡는다.
2. SPY 달력을 만들고 `cutoff = td[-10]`. 가격을 읽어 `price_features` 를 돈다.
3. 상장 판정: `last_price_date ≥ cutoff`. 비상장은 `universe` 에만 남고 `frame` 에서 빠진다(제외 사유는 `picks.rank_theme` 이 적는다).
4. RS: 전체 유니버스 5개 날짜 슬라이스 → `0.4·r3m + 0.2·r6m + 0.2·r9m + 0.2·r12m` → `xs_pct` 로 1~99.
5. 재무: `store.fundamentals(..., date_column="datekey")` → `pit_quarterly` → `add_ttm`(300일 span).
6. `fundamental_features`: 최신 신선 분기(`latest_rows`) 기준으로 런웨이·순부채/EBITDA·`nd_basis`·`maturity_wall_12m`·이자보상·희석·레드플래그·섹터·마진·`margin_headroom`·회귀(`opleverage`)·`fixed_cost_ratio`·`equity_leverage`·`marginal_producer`.
7. `price_beta_hist`: 참조가격 10년 저점→이후 고점 구간의 (ΔEBITDA_ttm / 저점 매출_ttm) ÷ log(P₁/P₀). 없으면 사유를 `inputs_unavailable` 에 적는다.
8. `frame` 조립: 가격 특성 + RS + 재무 특성 + 베타 + `fund_status`(`OK`/`STALE`/`NONE`) → `FEATURE_COLUMNS` 순서로 reindex.

### 출력

`FeatureSet.frame`(상장 구성원 × `FEATURE_COLUMNS`), `universe`(전 구성원 × `name, is_delisted, last_price_date, listed`), `theme_stats`(`listed_cutoff`, `rs_universe_n`, `margin_hist_quarters`, `theme_margin_p75`, `theme_margin_p25_xs`, `n_listed_without_fundamentals`, `price_beta_hist` 정보), `inputs_unavailable`.

## 불변식·규칙

- **PIT 규약**: 모든 재무 접근이 `datekey ≤ asof` 와 최초 보고분이다(`pit_quarterly`, 질의의 `date_column="datekey"`, `_sf1_covered` 의 `datekey <= ?`). 스냅샷 지표(런웨이·부채비율)도 예외로 두지 않는다. 같은 함수가 두 경로에서 쓰이므로 "어느 경로에서 호출됐는지" 는 호출자가 주는 `asof` 하나로만 갈린다. 이는 `docs/rules.md` 가 요구하는 "경로를 코드가 명시" 와 다르게, 분기 자체를 없애는 방식으로 규약을 만족한다.
- **§3.1 look-ahead 수정**: `adv20_usd` 를 조정 `close × volume` 으로 계산한다(`price_features` 주석, `docs/14` §3.6).
- **§2 조용한 절단 금지**: 재무 없는 상장 구성원 수를 `n_listed_without_fundamentals` 로 남기고 로그한다. SPY 달력 200일 미만이면 예외. 시총 0·음수는 결측으로 바꿔 E6(판정 불가)로 세게 한다. 없는 입력은 `INPUTS_UNAVAILABLE`, 쓰지 않는 입력은 `INPUTS_UNUSED` 에 적는다.
- **§1 선언값**: `TTM_MAX_SPAN_DAYS=300`, `STALE_MONTHS=15`, `LISTED_WINDOW_TD=10`, `MARGIN_HIST_*`, `MARGINAL_MIN_N=4`, `REG_*`, `OPLEV_MARGIN_FLOOR=0.05`, `DILUTION_TOL_DAYS=60`, `BETA_*`, `RS_WEIGHTS` 는 모듈 docstring 이 근거를 적은 선언값이다. 52주·VCP 창을 252로 되돌린 것도 "이름이 말하는 값으로" 맞춘 것이지 새 값이 아니다.
- **§4**: LLM 이 관여하지 않는다. 결정론 계산뿐이다.

## 심층 리뷰

1. **위험 · VERIFIED — `fundamental_features` 의 런웨이 대체 경로가 300일 TTM 규칙을 우회한다.**
   `fcf_ttm` 이 NaN 이면 `g4 = qt.groupby("ticker", sort=False).tail(4)...["fcf_q"]` 로 마지막 4행의 평균 × 4 를 쓴다. 그런데 TTM 이 NaN 이 되는 이유는 "4분기 미만" 만이 아니라 "4개는 있으나 span > 300일"(한 분기 결측)이나 "4개 중 하나의 `fcf_q` 결측" 도 있다. 그 경우에도 같은 행들로 평균을 내므로, 모듈 docstring 이 "결측 분기를 0 으로 더하지 않는다 · 400일은 한 분기 결측을 통과시킨다" 며 막은 상황이 런웨이에서는 그대로 통과한다. 게다가 `runway_basis_q` 가 4 로 찍히면 `picks._stock_block` 의 `rb_txt = "" if ... float(rb) == 4` 때문에 리포트에 대체 표시가 붙지 않는다. 임계를 바꾸라는 것이 아니고, 대체가 쓰였다는 사실을 별도 열(예: TTM 경로 여부)로 보이게 하는 것이 개선 방향이다.
2. **버그 의심 · VERIFIED — `price_features` 에서 `stage2` 가 221~251봉 종목에 `None` 이 아니라 `False` 로 확정된다.**
   `stage2` 는 `if n >= 221` 로 게이트되지만 그 안의 `from_low >= 0.30 and from_high >= -0.25` 는 `full = n >= 252` 일 때만 값이 있다. 221 ≤ n < 252 이면 `from_low` 가 NaN 이라 비교가 `False` 가 되고 `stage2=False` 가 나온다. 2026-08-26 에 52주 창을 120→252 로 되돌릴 때 `stage2` 의 게이트(221)는 함께 옮겨지지 않았다. 결과적으로 M 축의 `stage2` 구성 요소가 "모름" 대신 "0" 으로 들어간다(`axes._bool01`). M 은 관찰 지표라 선정에는 영향이 없지만, `docs/06` §8.2 가 "M 축 결측 표시" 를 만든 취지와 어긋난다.
3. **위험 · VERIFIED(코드 경로) / SUSPECTED(데이터 발생) — `price_beta_hist` 의 0·음수 참조가.**
   `dlogp = math.log(float(s.loc[t1]) / float(s.loc[t0]))` 는 저점 `s.loc[t0]` 이 0 이면 `ZeroDivisionError`, 음수면 `ValueError`(math domain)를 던진다. `load_reference_series` docstring 이 "`kind` 가 price 가 아니어도 쓴다" 고 하므로 스프레드·지수형 참조가 들어오면 가능하다. `backtest.theme_panel` 은 `(StoreError, ValueError, KeyError)` 만 잡으므로 `ZeroDivisionError` 는 테마 워커 전체를 죽인다. `dlogp <= 0` 검사는 log 계산 **뒤에** 있어 이 경우를 막지 못한다.
4. **위험 · SUSPECTED — 월말 격자의 참조가 시계열에 공표 지연이 반영되지 않는다(백테스트 경로).**
   `l1.physical` 은 `to_month_end`(`resample("ME").last()`)로 월말 라벨을 붙인다. FRED 월간 계열은 보통 그 달 1일 자로 그 달 평균을 싣고 다음 달에 공표되는데, 월말 라벨로 바뀌면 `s.index <= asof` 에서 asof=그 달 말일인 백테스트 격자가 그 달 값을 쓴다. 공표 전 값이므로 한 달 이내의 look-ahead 다. 오늘의 경로(asof = 스토어 최종일, 월중)에서는 라벨이 asof 뒤라 걸리지 않는다. 빈티지(재개정) 문제도 같은 자리에 있다. T 축 관찰 지표 하나에 한정된다.
5. **위험 · SUSPECTED — `theme_margin_history` 의 자기이력이 생존 종목만으로 만들어진다.**
   재무는 `store.fundamentals(listed, ...)` 로 **그 asof 에 상장된** 종목만 읽는다. 백테스트에서 asof 이전 10년 사이에 폐지된 구성원의 과거 분기는 Σebitda/Σrevenue 에 들어가지 않는다. 생존한 종목의 마진이 더 높을 가능성이 크므로 P75 가 위로 치우치고 `margin_headroom` 이 커진다. 미래 정보는 아니지만 자기이력 분포 왜곡이고, `docs/rules.md` PIT 표가 "자기이력 백분위는 PIT 필요 — 분포가 왜곡된다" 고 적은 바로 그 범주다.
6. **개선 · VERIFIED — `nd_basis` 주석과 코드가 어긋난다.**
   주석은 "`nd_basis` 는 그대로 `mcap_nonpos` 라 사유도 남는다" 인데 바로 아래 `f.loc[f["net_debt_ebitda"].isna(), "nd_basis"] = "n/a"` 가 시총 0 인 종목을 `n/a` 로 덮는다. 또 `mcap_nonpos` 라는 이름은 "EBITDA ≤ 0 이라 시총 basis" 를 뜻하는데(`picks._ND_BASIS_TEXT` 가 그렇게 읽는다) 주석은 "시총이 0 이하" 로 읽히게 쓰였다. 판정에는 영향이 없다.
7. **개선 · VERIFIED — `regression_features` 는 행 위치로 12분기를 자른다.**
   `tail(REG_QUARTERS + 1)` 과 `.diff()` 는 결측 분기가 있으면 두 분기 이상을 건너뛴 차분을 한 쌍으로 쓴다. 같은 모듈의 `dilution_3y` 는 "행 위치가 아니라 날짜로 찾는다" 를 명시적으로 선언했으므로 비대칭이다. 또 마진이 NaN(매출 ≤ 0)이면 `oplev = b / OPLEV_MARGIN_FLOOR` 로 바닥값을 쓰는데, 이 분기는 `docs/06` §8.2 표에 적혀 있지 않다.
8. **좋은 점 · VERIFIED** — 0으로 나누기 방어가 촘촘하다: `interest_coverage` 는 `intexp_ttm > 0`, 마진·`fixed_cost_ratio` 는 `revenue_ttm > 0`, 시총 나눗셈은 `mcap_pos`, 희석은 `s0 > 0 and s1 > 0`, 회귀는 분산 하한, `rvol_expansion` 은 `v50 > 0`. `price_features` 가 마지막 시총이 0 이하이면 과거 값으로 거슬러 올라가지 않고 결측으로 두는 처리도 명시적이다.
9. **좋은 점 · VERIFIED** — RS 캐시 키에 `code_fingerprint("msa.l4.features")` 와 `store_end` 가 들어가고, 병렬 워커를 위해 원자적으로 쓴다.

## 테스트

- `tests/test_l4_features.py` (23개): PIT 절단·최초 보고분(`test_pit_cutoff_drops_filings_after_asof_and_keeps_first_report`, `test_future_filing_is_not_used_anywhere_in_features`), TTM 연속성, 신선도, 런웨이·순부채 규칙, 희석 날짜 매칭, 회귀, 마진 자기이력·한계생산자, 레드플래그, 가격 특성 벡터화 동치, RS, `price_beta_hist` 창·부호, VCP 특성화 테스트 다섯, EBITDA 결측 표시, 0·음수 시총.
- `tests/test_l4_data.py::test_picks_rare_earth_smoke` (data 마커, 실제 스토어).
- 공백:
  - 런웨이 대체 경로에서 "4행이 있으나 span > 300일" 인 경우의 테스트가 없다(심층 리뷰 1).
  - 221~251봉 종목의 `stage2` 값 테스트가 없다(심층 리뷰 2).
  - 참조가 저점이 0·음수인 경우의 `price_beta_hist` 테스트가 없다(심층 리뷰 3).
  - `build_features` 를 합성 스토어로 도는 단위 테스트가 없다. `fund_status` 의 `STALE`/`NONE` 분기와 `n_listed_without_fundamentals` 는 data 마커 테스트에만 기댄다.
