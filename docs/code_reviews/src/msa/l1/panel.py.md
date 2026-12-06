# src/msa/l1/panel.py

구성원 일별 가격(4,400만 행)을 DuckDB 한 패스로 **테마 × 일** 패널(수익률·거래대금·브레드스 재료)로 줄이고,
SPY 일별 시계열을 붙여 `ThemePanel` 로 돌려준다. 지문 캐시의 지문(`_fingerprint`)도 여기서 만든다.
L1 의 첫 단계다: `panel.py` → `fundamentals.py` → `physical.py` → `blocks.py` → `scoreboard.py` → `scan.py`
(`docs/02` §10). 백테스트(`backtest.py`)·L5·ops 도 같은 패널을 읽는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `ThemePanel` | `@dataclass(frozen) (frame, spy, built_from)` | — | — | `l1/scan.py`, `l1/blocks.py`, `l1/backtest.py`, `l1/structures.py`, `tests/_synth_l1.py` |
| `ThemePanel.wide(column)` | date × theme 행렬 | `DataFrame` | `KeyError`(없는 열) | `l1/blocks.py`, `l1/backtest.py`, `l1/scan.py` |
| `ThemePanel.index_level(weighting="ew")` | 누적 지수(시작 1.0), 가중별 1회 계산 | `DataFrame` | `KeyError`(ew/cw 외) | `l1/blocks.py`, `l1/backtest.py` |
| `ThemePanel.save(cache_dir=None)` | parquet·json 저장 | `FingerprintCache` | IO 오류 | `build_panel`, `tests/_synth_l1.py` |
| `load_cached_panel(cache_dir=None, fingerprint=None)` | 지문 없으면 최신 mtime | `ThemePanel` | `StoreError`(없음·불완전) | `ops/rejections.py`, `tests/test_l1_pipeline.py`, `tests/test_l1_blocks.py`, `tests/test_l1_backtest.py` |
| `build_panel(store, membership, *, cache_dir, force, threads=4, memory_limit="10GB")` | 캐시 우선, 없으면 SQL 집계 | `ThemePanel` | `StoreError`(구성원 0·집계 0행·SPY 없음) | `l1/scan.py`(`prepare_inputs`) |
| `spy_coverage(frame, spy)` | SPY 최종일·지연일 | `dict` | — | `build_panel`, `panel_from_frames`, `tests/test_l1_pipeline.py` |
| `panel_from_frames(frame, spy)` | 합성 패널 | `ThemePanel` | `KeyError`(열·인덱스) | `tests/_synth_l1.py` |
| 상수 `MIN_PRICE_USD`·`RET_CAP_HI`·`RET_CAP_LO`·`SPY_LAG_WARN_DAYS`·`SMA_WINDOW`·`NH_WINDOW`·`PANEL_COLUMNS` | — | — | — | `SPY_LAG_WARN_DAYS` 는 `cli.py`, `PANEL_COLUMNS` 는 테스트 |

비공개지만 외부가 쓰는 것: `_spy_series`(`tests/test_store_data.py`), `_fingerprint`(`tests/test_pit.py`).

## 데이터 흐름

**입력**

- DuckDB `prices`(`MSA_DUCKDB`, 읽기 전용): `ticker, date, close, closeunadj, volume, mcap`. `close` 는
  `docs/08` §3 표 63행에 따라 **분할+배당 조정 종가**(원본 `closeadj`)다.
- 임시 테이블 `members`(`Membership.frame` 의 `ticker, theme`, `store.query(..., frames=...)` 로 등록).
- SPY: `prices` 의 `ticker='SPY'` 행, 없으면 벌크 `funds.csv.zip`(`msa.data.store.etf_prices`)의 `closeadj`.
- 캐시: `$MSA_STATE/cache/l1_panel_<fp>.parquet`·`l1_spy_<fp>.parquet`·`l1_panel_<fp>.json`.
- 환경 변수: `MSA_STATE`, `MSA_DUCKDB`(간접, `Store`·`paths()`). 네트워크 없음.

**변환 (`_PANEL_SQL`)**

1. `px` — 구성원 티커의 가격 행(`close is not null`).
2. `w` — 티커별 창 함수: 전일 `close`·`closeunadj`·`mcap`, SMA200·126일 고저와 각 창의 관측 수.
3. `r` — 수익률 `close/close_prev − 1`, 단 전일 `closeunadj ≥ $1` 이고 `close_prev > 0` 일 때만.
4. `c` — 수익률을 [−95%, +300%] 로 자르고 잘린 건수(`capped`)를 센다.
5. 테마·일 집계 — `ret_ew`(평균), `ret_cw`(전일 시총 가중), `n_ret`·`n_listed`·`n_cw`, `dv = Σ close×volume`,
   `mcap_sum`, `n_sma200`·`n_above200`·`n_nh6m`·`n_nl6m`(이력 조건 충족 종목만), `n_capped`.
6. pandas 쪽 — 정수 열 `fillna(0)`, (date, theme) 인덱스, SPY 정렬, 가격 없는 테마 경고, `built_from` 메타.
7. `ThemePanel.index_level` — `(1 + r.fillna(0)).cumprod().where(r.notna().cummax())`: 첫 수익률 이후 NaN 은
   지수 정체.

**출력**: `ThemePanel`(frame: (date, theme) × `PANEL_COLUMNS`, spy: date × `close, dv`) 과 캐시 파일 3개.

**PIT**

- 이 패널은 백테스트 경로와 오늘의 스캔 경로가 **같이** 쓴다. 모든 창 함수가 `rows between … preceding and
  current row` 라 날짜 t 의 값은 t 이하 가격만 쓴다 — 가격 계열은 구조적으로 look-ahead 가 없다.
- 예외 두 가지를 같이 적는다. (a) 구성원은 **오늘의 분류를 전 구간에 소급**한다(폐지 종목 포함,
  `docs/02` §9) — 생존 편향은 막지만 분류 자체는 사후 정보다. (b) `close` 가 배당 조정 종가이므로
  **수준값**(`dv`, `mcap` 아님)에는 t 이후 배당의 조정 계수가 들어 있다 — 아래 심층 리뷰 1.
- 수익률(`close/close_prev`)은 조정 계수가 상쇄되어 총수익으로 정확하다.

## 불변식·규칙

- **§2 조용한 절단 금지**: 상·하한에 걸린 건수를 `n_capped`·`n_capped_total` 로 센다. $1 필터로 빠진 종목-일은
  `n_listed − n_ret` 로 드러난다. 가격 행이 없는 테마는 경고와 `themes_without_prices` 로 남긴다. SPY 가
  `prices` 에도 벌크에도 없으면 예외다(`_spy_series`). SPY 가 3일 넘게 뒤처지면 경고한다(`spy_coverage`).
- **§1**: `MIN_PRICE_USD = 1.0`(Fama-French 관례), `RET_CAP_HI = 3.0`·`RET_CAP_LO = -0.95`(데이터 오류 방어),
  `SPY_LAG_WARN_DAYS = 3`(주말·연휴) 은 머리말에 근거를 적은 선언값이다. 튜닝 대상이 아니다.
- 캐시 위생: 지문에 SQL 본문과 `msa.l1.blocks` 소스 해시를 넣어 코드가 바뀌면 캐시가 무효화된다
  (`_panel_code_version`).

## 심층 리뷰

1. **위험 · VERIFIED(코드), 크기는 SUSPECTED** — `_PANEL_SQL` 의 `sum(close * volume) as dv` 주석은
   "비조정 `closeunadj` 와 곱하면 asof 이후의 분할 계수만큼 틀리고, 그것은 미래를 보는 것이다" 라고 적는다.
   그런데 `docs/08` 에 따르면 `close` 자체가 **분할+배당** 조정 종가다. 배당 조정 계수도 t 이후 배당으로
   소급 계산되므로 같은 논리가 배당에도 적용된다 — 과거 `dv` 수준은 그 이후 누적 배당만큼 낮게 나온다.
   `liquidity_decay`(63일 / 1,260일 중앙값, SPY 대비)는 SPY 도 같은 공간이라 상당 부분 상쇄되지만, **테마
   배당수익률과 SPY 배당수익률의 차이**만큼 체계적으로 기운다(고배당 테마는 과거 거래대금이 상대적으로 더
   깎여 `liquidity_decay` 가 덜 감소한 것으로 보인다). 분할만 조정된 가격이 스토어에 없어서 생기는 트레이드오프이며,
   주석이 배당 쪽을 언급하지 않는다는 점이 문제다. 값 변경이 아니라 주석·`docs/02` 에 한계로 적을 일이다.
2. **위험 · SUSPECTED** — 창 함수가 `partition by ticker` 만 쓴다(`lag(close) over (partition by ticker order by
   date)`). `members` 에 같은 티커가 두 테마로 들어오면 같은 날짜에 행이 둘이 되고, `lag` 가 같은 날의 다른 행을
   가리켜 수익률 0 이 끼고 SMA·고저 창 길이가 반으로 줄어든다. `assign_members` 는 메타 한 행당 테마 하나를
   주므로 `tickers` 메타에 티커 중복이 없으면 안전하지만, `build_panel` 은 이 전제를 검사하지 않는다
   (`drop_duplicates()` 는 (ticker, theme) 쌍만 지운다). `partition by ticker, theme` 로 바꾸거나 티커 유일성
   단언을 두면 비용 없이 막힌다.
3. **위험 · VERIFIED** — `ThemePanel.index_level` 은 `r.fillna(0.0)` 이다. 구성원이 전부 빠진 달(비활성 구간)에
   지수는 정체하고 수익률 0 으로 보인다. 스캔 쪽 지표(`rv_ratio`·`months_since_peak`)는 이 정체 구간을 실제 0
   변동으로 읽는다. 백테스트는 `forward_excess` 가 비활성 구간을 제외하므로 전진 수익률은 보호된다. 지표 쪽의
   영향은 비활성 테마가 드물어 작다.
4. **개선 · VERIFIED** — 지문(`_panel_code_version`)이 `msa.l1.blocks` 소스는 넣지만 `blocks.py` 가 부르는
   `msa.vendor.vcp`·`msa.vendor.taa_signals`·`msa.dates.to_month_end` 는 넣지 않는다. 벤더 코드나 월말 규칙이
   바뀌면 지표 캐시가 `--force` 없이 옛 값을 낸다. 2026-09-06 리뷰가 고친 결함과 같은 종류다.
5. **좋은 점 · VERIFIED** — `_spy_series` 의 벌크 대체 경로가 `closeadj` 를 `close` 로 바꿔 이름 붙여 스토어의
   `close`(= 원본 `closeadj`) 와 같은 공간을 유지하고, `dv` 도 같은 규약으로 만든다. 두 경로가 섞여도 RS·초과수익의
   단위가 같다.
6. **좋은 점 · VERIFIED** — 브레드스 분자(`n_above200`, `n_nh6m`)가 `n_hist200 >= 200`·`n_hist126 >= 126`
   조건을 걸어 상장 직후 종목이 "신고가" 로 잡히지 않는다.

## 테스트

- `tests/test_l1_pipeline.py`: `test_panel_index_level_and_wide`, `test_panel_cache_roundtrip`,
  `test_spy_coverage_*` 3종, `test_panel_from_frames_carries_spy_coverage`.
- `tests/test_store_data.py::test_spy_is_obtainable_even_when_the_store_has_none`: `_spy_series` 가 스토어든
  벌크든 SPY 를 얻는지(실제 스토어 픽스처 필요).
- `tests/test_l1_blocks.py`·`tests/test_l1_backtest.py` 의 `@pytest.mark.data` 테스트가 실제 캐시 패널을 읽는다.
- 공백: `_PANEL_SQL` 자체(상·하한, $1 필터, 브레드스 이력 조건, `ret_cw` 가중)를 작은 DuckDB 픽스처로 검증하는
  단위 테스트가 없다. 티커 중복 시 동작도 테스트가 없다.
