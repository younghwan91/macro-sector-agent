# src/msa/data/schema.py

코드가 읽는 DuckDB 스토어의 테이블·컬럼·타입을 선언한 **스키마 계약**이다. 값은 실제 Sharadar 스토어(`~/data/us_micro.duckdb`, 2026-12-06 실측)의 `information_schema` 를 옮긴 것이다.
계층 코드가 원시 SQL 로 테이블을 부르므로, 합성 데모·무료 데이터 적재 같은 다른 스토어가 같은 경로를 타려면 이 스키마를 그대로 만들어야 한다. L0 데이터 계층의 바닥이다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `STORE_SCHEMA` | `dict[str, tuple[tuple[str, str], ...]]` — 테이블 8개(`actions`·`estimates`·`fundamentals`·`insiders`·`institutions`·`prices`·`sp500`·`tickers`) | 선언 | — | `demo.py`, `tests/test_store_contract.py` |
| `STORE_META_TABLE` | `"store_meta"` | 선택 테이블 이름 | — | `data/store.py`(`Store.meta`), `demo.py`, `tests/test_store_contract.py`, `tests/test_store_source.py` |
| `create_tables` | `(con, *, with_meta: bool) -> None` | 빈 테이블 생성 | `duckdb.Error`(이미 있으면) | `demo.py::build_store`, `tests/test_store_contract.py`, `tests/test_store_source.py` |

## 데이터 흐름

- 입력: DuckDB 연결(`con`).
- 변환: 테이블마다 `create table {table} ("col" TYPE, …)` 를 ordinal 순서대로 실행한다. `with_meta` 면 `store_meta(key VARCHAR, value VARCHAR)` 도 만든다.
- 출력: 빈 테이블. 단위·의미는 이 파일에 적혀 있지 않고 `data/store.py` 머리말이 진다(예: `prices.mcap` 은 달러, `close` 는 조정 종가, `fundamentals.dimension` 은 `ARQ` 뿐).
- PIT: `fundamentals` 는 `calendardate`(회계기간)·`datekey`(공시일) 둘을 가진다. PIT 정렬 키는 `datekey` 이고 이 스키마에 `reportperiod` 는 없다(규약 "reportperiod 로 정렬하지 않는다" 와 맞다).

## 불변식·규칙

- 스키마가 인터페이스다 — 새 추상화 대신 테이블 모양을 계약으로 둔다(머리말).
- `store_meta` 의 `source`·`min_tickers`(그리고 `data/store.py` 가 읽는 `price_provider`·`survivorship_free`)는 스토어의 자기 선언이다. 없으면 Sharadar 스토어로 본다.
- `tests/test_store_contract.py` 의 `data` 마커 테스트가 실제 스토어와 이 선언을 대조한다.

## 심층 리뷰

짧은 선언 파일이다(163줄 중 대부분이 컬럼 목록).

- **개선 (VERIFIED)** — `store_meta` 가 받을 수 있는 키의 목록이 이 파일 머리말 표에 `source`·`min_tickers` 둘만 있다. 실제로 `src/msa/data/store.py::store_note` 와 `require_backtest_store` 는 `price_provider`·`survivorship_free` 도 읽고, 특히 `survivorship_free != "true"` 면 백테스트를 거부한다. 계약 문서가 이 모듈인 만큼 네 키 모두(값 형식 `"true"` 문자열 포함) 여기 적혀야 무료 적재기를 만드는 사람이 놓치지 않는다.
- **개선 (VERIFIED)** — `create_tables` 는 테이블 이름을 따옴표 없이, 컬럼 이름은 따옴표로 감싼다. 현재 이름에는 예약어가 없어 문제가 없다. 테이블 이름도 같은 방식으로 감싸면 일관된다.
- **개선** — 스키마는 타입만 선언하고 키·NOT NULL·유일성(예: `prices(ticker, date)` 유일, `fundamentals(ticker, calendardate, datekey, dimension)`)을 선언하지 않는다. 무료 적재기가 중복 행을 넣어도 계약 검사로는 잡히지 않는다. 실제 Sharadar 스토어에도 제약이 없다면 계약을 실측에 맞춘 결과이므로 의도일 수 있다.
- **좋은 점** — 실측 스키마를 코드로 고정하고 `data` 테스트로 실제 스토어와 대조하는 구조라, 스토어가 바뀌면 테스트가 먼저 깨진다.

## 테스트

- `tests/test_store_contract.py` — 실제 스토어 대조(`data` 마커), `create_tables` 로 만든 빈 스토어가 `Store` 를 통과하는지.
- `tests/test_store_source.py` — `store_meta` 를 가진 스토어의 출처 표기·백테스트 거부.
- `tests/test_demo.py` — `build_store` 를 통한 간접 사용.
- 공백: 중복 행·NULL 키에 대한 계약 검사가 없다(스키마가 선언하지 않으므로).
