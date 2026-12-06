# src/msa/l1/fundamentals.py

테마 × 월말 재무 집계 패널(`FundPanel`)을 만든다 — D(밸류)·E(자본 사이클)·F(펀더멘털) 블록과 축 1 동일
구성원(same-store) 폴백, 진입·퇴출 액션 카운트의 재료다. 전부 DuckDB SQL 로 계산하고 pandas 는 액션의
36개월 이동합만 한다. 파이프라인에서 `panel.py` 다음, `blocks.py` 앞이며 캐시는 `scan.load_or_build_fund` 가 맡는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `FundPanel` | `@dataclass(frozen) (frame, same_store, actions, built_from)` | — | — | `l1/scan.py`, `l1/blocks.py`, `tests/_synth_l1.py`, `tests/test_l1_pipeline.py` |
| `FundPanel.wide(column)` | 세 표 중 그 열이 있는 표를 date × theme 로 | `DataFrame` | `KeyError` | `l1/blocks.py` |
| `grid_dates(start, end)` | 월말 격자 + 부분 월 한 행 | `DataFrame(me, bucket)` | — | 내부, `tests/_synth_l1.py`, `tests/test_l1_pipeline.py` |
| `build_fund_panel(store, membership, *, start="1998-01-31", end=None)` | 항상 계산(캐시 없음) | `FundPanel` | `StoreError`(구성원 0, 집계 0행) | `l1/scan.py`(`load_or_build_fund`), `tests/test_pit.py`(data) |
| 상수 `TTM_MAX_SPAN_DAYS=400`·`STALE_MONTHS=15`·`LAG_GAP_TOL_DAYS=60`·`FUND_COLUMNS` | — | — | — | `FUND_COLUMNS` 는 `tests/_synth_l1.py` |

비공개 SQL 문자열 `_QUARTERLY_SQL`·`_GRID_SQL`·`_AGG_SQL`·`_ACTIONS_SQL`·`_ss_sql()` 은 `panel._panel_code_version`
이 지문에 넣는다.

## 데이터 흐름

**입력**

- DuckDB `fundamentals`: `ticker, dimension('ARQ'), calendardate, datekey, revenue, capex, depamor, assets,
  ebitda, ebit, netinc, taxexp, debt, cashneq, sharesbas, equity, intangibles, invcap, fcf`.
- DuckDB `prices`: 월별 마지막 행의 `mcap, ev`.
- DuckDB `actions`: `ticker, date, action`(`EXIT_ACTIONS`·`ENTRY_ACTIONS`·`'acquisitionof'`).
- 임시 테이블 `members`(ticker, theme), `month_ends`(me, bucket) — `store.temp_tables` 로 등록.
- `end` 기본값은 `store.store_end()`, 없으면 **오늘**.

**변환**

1. `_QUARTERLY_SQL` → 임시 테이블 `q_ttm`:
   - `msa.data.pit.first_reported_quarterly_sql` — ARQ 만, 같은 `calendardate` 는 **가장 이른 `datekey`(최초 보고분)**.
   - TTM = 직전 4분기 합. 4개가 다 있고 `cd_3back ≥ calendardate − 400일` 일 때만 유효(`ttm_valid_replace_sql`).
   - 지연 열 `lag(4)`(YoY 매출·자산·EBITDA)·`lag(12)`(3년 전 주식수)는 달력 목표 ±60일 안일 때만 남긴다
     (`yoy_gap_ok`·`y3_gap_ok`). 거른 건수를 `_LAG_GAP_COUNT_SQL` 로 세어 로그와 `built_from["lag_gaps"]` 에 싣는다.
2. `_GRID_SQL` → 임시 테이블 `grid`: 구성원 × 월말 교차 → `asof join` 으로 `datekey ≤ me` 인 최신 분기 →
   `calendardate ≥ me − 15개월` 인 것만(`fresh`) → 그 달 마지막 가격 행의 `mcap, ev` 를 붙인다.
3. `_AGG_SQL` — 테마·월 집계: 밸류 중앙값 5종(분모 > 0 인 종목만, `ev_ebitda` 는 EBITDA > 0 만), 적자 비율
   `ebitda_nonpos_share`, 비율 분자·분모를 **같은 종목 집합**으로 짝맞춘 합계(`capex_ttm_sum`/`da_ttm_sum`,
   `*_ss` 쌍 등).
4. `_ss_sql(10)`·`_ss_sql(5)` — t 와 t−N년 **양쪽에 TTM 매출이 있는** 종목만의 합·중앙값 비율·수·커버리지,
   구간 내 `acquisitionof` 건수 ≥ 1 인 종목 수(`ma_n`).
5. `_ACTIONS_SQL` — 테마·월별 퇴출·진입 건수 → pandas 에서 전 월말 격자로 펼쳐 36개월 이동합(`min_periods=1`).
6. `finally` 에서 `grid`·`q_ttm` 을 지운다.

**출력**: `FundPanel(frame=FUND_COLUMNS, same_store=ss10_*·ss5_*, actions=exits_36m·entries_36m·exits_1m·entries_1m,
built_from={…, "pit": "datekey, first-reported"})`.

**PIT (경로별)**

- 머리말이 명시한다: **두 경로 모두 PIT 를 쓴다.** `CLAUDE.md` PIT 표는 오늘의 스캔에서 스냅샷 지표(부채비율 등)에
  정정치를 허용하지만, 한 모듈에서 두 규칙을 섞지 않으려고 더 엄격한 쪽(`datekey` 기준 최초 보고분)으로 통일했다.
  `docs/02` §10 끝 인용문과 같은 결정이다.
- 백테스트 경로: `datekey ≤ me` asof + 최초 보고분 → look-ahead 없음. `reportperiod` 정렬은 쓰지 않는다.
- `mcap`·`ev` 는 그 달 마지막 가격 행 — 날짜 ≤ 월말이므로 PIT.
- 액션은 `last_day(a.date)` 버킷에 들어가므로 월말 t 에는 t 월 전체 액션이 들어간다(부분 월에서는 store_end 이후
  액션이 없으므로 미래가 섞이지 않는다는 주석이 있다).

## 불변식·규칙

- **§2**: 지연 간격으로 거른 건수 기록(`lag_gaps`), 적자 기업 제외 비율 `ebitda_nonpos_share` 를 반드시 돌려줌
  (`docs/02` §D), 동일 구성원 `ss*_n`·`ss*_coverage` 동반(`docs/04` 축 1 규정 1~3), 집계 0행이면 예외.
- **§1**: `TTM_MAX_SPAN_DAYS=400`(출처 없음, `docs/02` 상수표가 "수용된 위험" 으로 기록), `STALE_MONTHS=15`
  (SEC 제출 기한에서 구성적으로 도출), `LAG_GAP_TOL_DAYS=60`(`l4/features.py` `DILUTION_TOL_DAYS` 와 같은 값·같은
  의미)은 선언값이다. 바꿀 대상이 아니다.
- PIT 규약: `datekey`·최초 보고분을 `msa.data.pit` 의 공용 SQL 조각으로 만든다 — L3 와 같은 함수를 쓴다.

## 심층 리뷰

1. **위험 · VERIFIED(코드), 영향 SUSPECTED** — `_GRID_SQL`: `g as (select m.ticker, m.theme, me.me, me.bucket from m
   cross join me)` 다음 `asof join` 과 `fresh`(`calendardate >= me - interval 15 month`) 만 건다. **상장 상태 조건이
   없다.** 폐지된 종목은 마지막 분기가 15개월 지날 때까지 `n_reporting`·`capex_ttm_sum`·`da_ttm_sum`·`assets_*`·
   `revenue_*` 합계와 동일 구성원(`_ss_sql` 의 `grid where revenue_ttm > 0`)에 계속 들어간다. `mcap`·`ev` 는 가격 행이
   없어 null 이므로 밸류 중앙값에서는 빠지지만, E 블록의 `capex_to_da`·`asset_growth` 와 F 블록의 `rev_yoy` 는 폐지 후
   최대 15개월 동안 묵은 값을 섞는다. `STALE_MONTHS` 의 근거(제출 기한 + 1분기 결측)는 살아 있는 기업에 대한 것이다.
   자본 사이클 저점(퇴출이 몰리는 구간)에서 가장 크게 작동할 수 있다. 값을 바꾸자는 것이 아니라 이 효과를 측정해
   문서에 적을 일이다.
2. **개선 · VERIFIED** — `_AGG_SQL` 은 비율 짝맞추기를 원칙으로 선언하면서(주석 "비율의 분자·분모는 같은 종목
   집합에서 나와야 한다") `taxexp_ttm_sum`·`netinc_ttm_sum` 은 짝을 맞추지 않는다(`sum(taxexp_ttm)`, `sum(netinc_ttm)`).
   `blocks._block_e` 가 이 둘로 `t_eff = taxexp/(netinc+taxexp)` 를 만든다. `clip(0, 0.4)` 가 피해를 막아 주지만,
   2026-08-25 `capex/D&A` 17.12 사고와 같은 종류의 비대칭이 남아 있다.
3. **개선 · VERIFIED** — `build_fund_panel`: `end = str(se) if se else pd.Timestamp.today().strftime(...)`. 스토어가
   최종일을 못 주면 조용히 **오늘**로 격자를 만든다. 그러면 가격이 없는 월말까지 묵은 재무가 asof 로 이어 붙는다.
   `scan.load_or_build_fund` 는 패널의 `store_end` 를 `end` 로 넘기므로 운영 경로에서는 발동하지 않지만, 이 대체에
   경고 로그가 없다(§2 관점).
4. **위험 · VERIFIED** — `_ACTIONS_SQL` 결과를 `ex.reindex(index=all_me, …)` 로 펼치므로 `start`(1998-01-31) 이전
   액션은 버려지고 36개월 이동합은 `min_periods=1` 로 시작한다. 1998~2000 의 `exits_36m`·`entries_36m` 은 과소다.
   주 창(2011–)에는 영향이 없고 보조 창에만 걸리며, 버린 건수는 세지 않는다.
5. **좋은 점 · VERIFIED** — 결측 분기를 0 으로 더하지 않는다(4분기 전부·span 조건). `lag(4)` 가 실제로 1년 전을
   가리키는지 ±60일로 확인하고, 거른 건수를 메타에 남긴다. 한 분기를 거른 기업의 YoY 가 2년 성장률로 섞이는 흔한
   결함을 막는다.
6. **좋은 점 · VERIFIED** — `try/finally` 로 임시 테이블을 지워 같은 세션의 후속 쿼리가 옛 `grid` 를 보지 않는다.

## 테스트

- `tests/test_l1_pipeline.py::test_fund_wide_selects_from_three_tables`, `::test_grid_dates_adds_partial_month`.
- `tests/test_pit.py::test_l1_fund_panel_identical_to_cache_built_with_old_sql`(`@pytest.mark.data`) — 실제 스토어로
  옛 SQL 캐시와 대조한다. 지문이 SQL 본문 해시를 포함하므로 옛 캐시 파일이 새 지문 이름으로 존재할 수 없어 대개
  `skip` 될 것으로 보인다(SUSPECTED).
- `tests/_synth_l1.py` 가 합성 `FundPanel` 을 만들어 블록·스코어보드 테스트에 넘긴다.
- 공백: **SQL 자체의 단위 테스트가 없다.** 최초 보고분 선택, TTM span 조건, 지연 간격 필터, 비율 짝맞추기, 동일
  구성원 커버리지, 폐지 종목 처리 어느 것도 작은 DuckDB 픽스처로 검증되지 않는다. 이 모듈의 결함 이력
  (2026-08-24 지연 간격, 2026-08-25 짝맞추기)이 모두 SQL 안에 있었다는 점에서 가장 큰 공백이다.
