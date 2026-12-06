# src/msa/data/store.py

L0 데이터 계층의 유일한 DuckDB 진입점이다. 읽기 전용(`duckdb.connect(read_only=True)`)으로 열고, 테이블 존재를 확인한 뒤 가격·메타·재무·액션 조회와 ETF 벌크(`funds.csv.zip`) 보충을 제공한다.
"요청보다 적게 받으면 던진다(`ShortRead`)" 와 "단위 환산은 여기 한 곳에서만" 이 이 모듈의 두 축이다. 스토어 자기 선언(`store_meta`)으로 출처 표기와 백테스트 허용 여부도 여기서 정한다. L1·L3·L4·ops·cli·doctor 가 모두 이 모듈을 거친다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `MCAP_UNIT_ALREADY_APPLIED` | `1_000_000` | 상수(이미 곱해진 단위의 기록) | — | 같은 파일, 테스트 |
| `ETF_IN_STORE`·`ETF_COLUMNS`·`KNOWN_TABLES`·`EXIT_ACTIONS`·`ENTRY_ACTIONS` | 상수 | — | — | `l4/backtest.py`, `universe.py`, 같은 파일 |
| `store_note` | `(meta) -> str \| None` | 출처·가격 제공자·생존 편향 표기 한 줄, Sharadar 면 None | — | `doctor.py`, `l1/scan.py`, `pipeline/daily.py` |
| `require_backtest_store` | `(db_path=None) -> None` | — | `BacktestStoreRefused`, `StoreError`, `SchemaDrift` | `l1/backtest.py`, `l4/backtest.py`, `l4/structures.py` |
| `Store.__init__` | `(db_path=None)` | 읽기 전용 연결 | `StoreError`(파일 없음), `SchemaDrift`(테이블 없음) | 거의 모든 계층 |
| `Store.meta` | `() -> dict[str, str]` | `store_meta` 내용, 테이블 없으면 `{}` | — | `doctor.py`, `l1/scan.py`, `require_backtest_store` |
| `Store.tickers_min_rows`·`scalar`·`columns` | 보조 조회 | — | `SchemaDrift`(`columns`) | 같은 파일, cli |
| `Store.temp_tables` | `(**frames) -> contextmanager` | DataFrame 을 임시 뷰로 등록·해제 | — | `l1/fundamentals.py` |
| `Store.query` | `(sql, params=None, *, min_rows, what=None) -> DataFrame` | 결과 | `ShortRead` | `l1/fundamentals.py`, `l1/panel.py`, `l3/contracts.py`, `l4/features.py`, `l4/structures.py`, `l4/backtest.py` |
| `Store.execute` | `(sql, params=None) -> None` | — | `duckdb.Error` | 같은 파일 |
| `Store.configure` | `(*, threads=None, memory_limit=None) -> None` | 세션 설정 | `duckdb.Error` | `l1/panel.py` |
| `Store.store_end` | `() -> date \| None` | `max(prices.date)` | — | cli, doctor, l1, l4, pipeline 등 다수 |
| `Store.latest_mcap` | `(tickers=None, asof=None) -> Series` | 종목별 최근 non-null 시총(달러), index ticker | `duckdb` 파서 오류(`tickers=[]`) | `l1/scan.py`, `l3/contracts.py` |
| `Store.close_series` | `(ticker, start=None, end=None) -> Series` | 조정 종가, 없으면 **빈 시리즈** | `SchemaDrift`(벌크 스키마 변경) | `l4/features.py` |
| `Store.tickers_with_prices` | `(tickers, start=None, end=None) -> set[str]` | 가격 행이 하나라도 있는 종목 | — | `universe.py` |
| `Store.prices` | `(tickers=None, start=None, end=None, *, columns, min_rows, expect_tickers=None, absent_expected=False) -> DataFrame` | 가격 행 | `ShortRead`, `ValueError`(`tickers=[]`) | `ops/check.py`, `l4/features.py` |
| `Store.tickers_meta` | `(…, *, min_rows) -> DataFrame` | `tickers` 메타 | `ShortRead` | `themes.py`, `universe.py`, cli, `l4/features.py` |
| `Store.fundamentals` | `(tickers=None, *, fields, …, min_rows) -> DataFrame` | ARQ 재무 | `ShortRead`, `SchemaDrift`(없는 필드) | `l4/features.py` |
| `Store.actions` | `(kinds=None, start=None, end=None, *, min_rows) -> DataFrame` | 기업 액션 | `ShortRead` | `l4/backtest.py`, `universe.py` |
| `Store.table_stats`·`null_rates` | 진단 | `TableStat` 목록, 열별 결측률 | `SchemaDrift` | cli(`data status`) |
| `Store.close`·`__enter__`·`__exit__` | 컨텍스트 매니저 | — | — | 다수 |
| `etf_prices` | `(tickers, *, min_rows, raw_dir=None, cache_dir=None, absent_expected=False) -> DataFrame` | `ETF_COLUMNS` | `ValueError`(빈 요청), `StoreError`(zip 없음), `ShortRead`, `SchemaDrift` | cli, `l1/physical.py`, `l1/panel.py` |
| `etf_prices_or_empty` | `(store, tickers, …) -> DataFrame` | 자기 선언 스토어면 `prices` 에서, 아니면 벌크, 실패하면 빈 프레임(경고) | — | cli, `l1/physical.py`, `l1/scan.py` |
| `etf_series` | `(df, symbol) -> Series \| None` | 한 ETF 의 조정 종가 | — | `l1/physical.py` |
| `empty_etf_frame` | `() -> DataFrame` | 같은 열의 빈 프레임 | — | 같은 파일 |
| `TableStat` | frozen dataclass | — | — | cli |

## 데이터 흐름

- 입력: `MSA_DUCKDB`(기본 `~/data/us_micro.duckdb`), `MSA_SHARADAR_RAW`(벌크 `funds.csv.zip`), `MSA_STATE/cache`(ETF parquet 캐시).
- 변환:
  - 조회 메서드는 `_ticker_date_where`·`_in_clause`·`_date_clauses` 로 바인딩 파라미터 SQL 을 만든다(티커는 대문자화). 결과는 `_guard` 가 `min_rows`·`expect_tickers` 미달이면 `ShortRead`, 요청 티커가 빠졌으면 WARNING(호출자가 직접 세면 `absent_expected=True` 로 DEBUG)을 남긴다.
  - `latest_mcap` 은 `arg_max(mcap, date)` 로 `date ≤ asof` 안 최근 non-null 시총.
  - `close_series` 는 `prices` 가 비고 `ETF_IN_STORE`(SPY 등) 종목이면 벌크 `closeadj` 로 넘어간다.
  - `etf_prices` 는 zip 안 CSV 를 pyarrow 로 스트리밍해 요청 티커만 거르고, 지문(티커 집합 + zip 크기·수정시각) 이름의 parquet 에 캐시한다. 검증 통과 후에만 임시 파일 + `os.replace` 로 쓴다.
- 출력: DataFrame·Series·dict. 쓰기는 ETF 캐시 parquet 뿐이다.
- 단위: `prices.mcap` 은 이미 달러(Sharadar 백만 단위를 적재 때 곱했다 — `MCAP_UNIT_ALREADY_APPLIED`, 다시 곱하지 않는다), `close` 는 조정 종가, 벌크 ETF 는 `closeadj` 를 `close` 로 쓴다. `fundamentals` 는 ARQ 뿐이고 `datekey` 가 공시일이다.
- PIT: `latest_mcap(asof)` 는 `date ≤ asof` 컷만 하고 PIT 메타(상장 상태)는 보지 않는다 — `l4/structures.py` 머리말이 "PIT 가 아니므로 이 경로에서 쓰지 않는다" 고 적는다. `fundamentals` 의 최초 보고분 규칙은 `data/pit.py` 가 진다. `require_backtest_store` 는 생존 편향이 있는 스토어로 백테스트하는 것을 막는다.

## 불변식·규칙

- `CLAUDE.md` §2: 모든 조회가 `min_rows` 를 필수 키워드로 받고 `_guard` 가 미달이면 던진다. 빠진 요청 티커는 잘린 개수까지 적는다("외 N개"). `tickers=[]` 는 "전부 거름" 이라 `ValueError`(필터 없음은 None). 벌크 스키마 변경(`SchemaDrift`)은 폴백하지 않고 올린다.
- 단위 환산은 `MCAP_UNIT` 한 곳(머리말) — 다른 계층은 환산하지 않는다.
- 읽기 전용 — 쓰기 경로를 제공하지 않는다. 스토어는 2026-09-10 에서 멈춰 있다(`CLAUDE.md` 운영 함정).
- PIT 규약·`docs/01` §5: 자기 선언 스토어는 `survivorship_free == "true"` 가 아니면 백테스트 거부.

## 심층 리뷰

- **버그 의심 (VERIFIED)** — `require_backtest_store` 는 `if meta and meta.get("survivorship_free") != "true"` 다. `store_meta` 테이블이 **있지만 비어 있으면** `meta()` 가 `{}` 를 돌려주고, 빈 dict 가 거짓이라 "Sharadar 스토어(자기 선언 없음)" 로 취급돼 통과한다. `meta()` 도 "테이블이 없으면 빈 dict" 와 "테이블은 있는데 행이 없음" 을 구분하지 않는다. 무료 적재기가 `create_tables(with_meta=True)` 후 키 삽입에 실패하면 생존 편향 스토어로 백테스트가 돈다. 테이블 존재 여부를 따로 돌려주거나, 테이블이 있으면 `survivorship_free` 키를 필수로 하는 편이 맞다.
- **위험 (VERIFIED)** — `Store.__init__` 은 연결을 연 뒤 `_verify_schema()` 를 부르고, 거기서 `SchemaDrift` 가 나면 `self._con` 을 닫지 않는다. 객체가 반환되지 않아 `with` 블록의 `__exit__` 도 돌지 않는다. CPython 에서는 참조가 사라지며 대개 닫히지만, DuckDB 는 같은 파일의 읽기 전용 연결과 쓰기 연결이 공존하지 못하므로 트레이스백이 프레임을 붙잡는 동안(예: doctor 가 예외를 잡고 계속 진행) 잠금이 남을 수 있다(SUSPECTED 발생). `try: … except: self._con.close(); raise` 한 줄로 막힌다.
- **위험 (VERIFIED, 잠재)** — `latest_mcap(tickers=[])` 은 `_ticker_date_where` 를 쓰지 않고 `_in_clause` 를 직접 불러 `ticker in ()` 을 만든다. `_in_clause` 독스트링은 "빈 목록은 호출자가 먼저 거른다" 고 하는데, 다른 메서드(`_ticker_date_where`)는 `ValueError` 로 거르고 `latest_mcap` 만 거르지 않는다. DuckDB 파서 오류(형이 다른 예외)로 죽는다. 현재 호출자 `l3/contracts.py` 는 구성원 0명을 `InputsError` 로 먼저 막고 `l1/scan.py` 는 `tickers=None` 이라 드러나지 않는다. 또 `latest_mcap` 은 `_guard` 를 거치지 않아 결과가 0행이어도 빈 Series 를 돌려준다 — 모듈의 "빈 결과를 조용히 흘려보내지 않는다" 원칙과 어긋난다.
- **위험 (VERIFIED)** — `close_series` 는 스토어에도 벌크에도 없으면 빈 시리즈를 돌려준다(경고 로그 동반). 독스트링에 "호출자가 판단한다" 고 명시돼 있고 유일한 호출자 `l4/features.py` 가 `len(spy) < 200` 이면 `StoreError` 를 던지므로 지금은 안전하다. 다만 새 호출자는 `min_rows` 없이 빈 결과를 받게 된다 — 다른 조회 메서드와 계약이 다르다.
- **개선 (VERIFIED)** — `configure` 는 `memory_limit` 를 `f"set memory_limit = '{memory_limit}'"` 로 끼워 넣는다. 호출자 `l1/panel.py` 의 내부 값이라 주입 위험은 낮지만 따옴표가 든 값은 SQL 오류가 된다. `meta()` 도 `select key, value from {STORE_META_TABLE}` 로 상수를 끼우고, 같은 키가 두 행이면 마지막 행이 조용히 이긴다.
- **개선 (VERIFIED)** — ETF parquet 캐시는 지문(요청 티커 집합 + zip 크기·수정시각)마다 새 파일이고 지우는 경로가 없다. 요청 집합이 테마 구성에 따라 바뀌면 `state/cache/etf_*.parquet` 가 계속 쌓인다. 또 캐시 적중 시에는 parquet 를 그대로 믿는다 — `_guard` 는 다시 돌지만 열 스키마 검사(`SchemaDrift`)는 zip 경로에서만 일어난다.
- **개선 (VERIFIED)** — `_BULK_FALLBACK_SAID` 는 모듈 전역 집합이라 같은 프로세스에서 여러 테스트·여러 스토어를 돌리면 두 번째부터 INFO 가 나오지 않는다. 의도(되풀이 방지)는 주석에 있고, 테스트가 이 로그를 단언한다면 순서 의존이 된다.
- **좋은 점** — `_guard` 가 잘린 티커 수를 "외 N개" 로 적고 전문을 DEBUG 로 남긴다(§2 를 로그 수준까지 지킴). 캐시는 검증 통과 후에만, 원자적 교체로 쓴다. 벌크 폴백이 `SchemaDrift` 만은 삼키지 않는 구분(없음 = 폴백, 형이 바뀜 = 실패)이 정확하다. 단위·ETF 적재 여부 같은 실측 사실이 날짜·커밋과 함께 독스트링에 남아 있다.

## 테스트

- `tests/test_store_pure.py`(12개) — `_ticker_date_where`(필터 없음·대문자화·날짜·빈 목록 오류), `_guard`(`min_rows` 경계·종목 수·빠진 티커 경고), 단위 상수, 액션 상수 서로소, `close_series` 의 벌크 폴백과 폴백 실패 시 빈 결과.
- `tests/test_store_source.py`(9개) — `store_meta` 자기 선언, `store_note`, `require_backtest_store` 거부·통과, `etf_prices_or_empty` 의 스토어 경로.
- `tests/test_store_contract.py`(8개, 1개 `data`) — 선언 스키마와 생성 테이블 일치, `min_tickers` 자기 선언(기본·통과·미달·형식 오류·`membership_from_store`), 빈 ETF 요청, 실제 스토어 대조. 테이블 없는 스토어의 `SchemaDrift` 는 `tests/test_doctor.py::test_store_without_expected_tables_fails` 가 본다.
- `tests/test_store_data.py`(17개)·`tests/test_store_surface.py`(11개) — 실제 스토어(`data` 마커).
- `tests/test_ops_check.py` — `ShortRead` 경로.
- 공백: **빈 `store_meta` 테이블**로 `require_backtest_store` 를 부르는 경우, `latest_mcap(tickers=[])`, `SchemaDrift` 후 연결이 닫히는지, 캐시 적중 경로의 스키마 검사를 보는 테스트가 없다.
