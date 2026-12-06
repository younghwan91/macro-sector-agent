# src/msa/data/pit.py

PIT(point-in-time) 분기 재무와 TTM 의 **단일 구현**이다. SQL 조각(L1 `fundamentals`·L3 `contracts` 가 DuckDB 에서 쓴다)과 pandas 함수(L4 `features` 가 쓴다) 두 경로를 같은 규칙으로 제공한다.
규칙은 셋이다: 같은 `(ticker, calendardate)` 는 가장 이른 `datekey`(최초 보고분)만, TTM 은 4분기가 전부 있고 4번째가 `span_days` 이내일 때만, 기준일에서 `stale_months` 보다 오래된 최신 분기는 모름. L0 데이터와 L1·L3·L4 특성 계산 사이에 있다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `PIT_KEY` | `("ticker", "calendardate")` | 상수 | — | 같은 파일 |
| `TtmField` | `NamedTuple(col, expr, out, n)` | TTM 한 항목의 SQL 철자 | — | `l1/fundamentals.py`, `l3/contracts.py` |
| `L1_TTM_FIELDS` | 8개(`revenue`·`abs(capex)`·`depamor`·`ebitda`·`ebit`·`netinc`·`taxexp`·`fcf`) | 상수 | — | `l1/fundamentals.py` |
| `L3_TTM_FIELDS` | `L1_TTM_FIELDS[:4]` | 상수 | — | `l3/contracts.py` |
| `first_reported_quarterly_sql` | `(select_list, *, from_clause="fundamentals f", where_extra="") -> str` | `q0`·`q` CTE 본문 | — | `l1/fundamentals.py`, `l3/contracts.py` |
| `ttm_window_sql` | `(fields=L1_TTM_FIELDS) -> str` | `sum(expr) over w4 as out, count(col) over w4 as n` 목록 | — | `l1/fundamentals.py`, `l3/contracts.py` |
| `ttm_valid_case_sql` | `(field, span_days) -> str` | 유효성 `case` | — | `ttm_valid_replace_sql` |
| `ttm_valid_replace_sql` | `(fields, span_days) -> str` | `select * replace (…)` 안쪽 | — | `l1/fundamentals.py` |
| `pit_quarterly` | `(fund, asof) -> DataFrame` | ARQ·`datekey ≤ asof`·최초 보고분, ticker·calendardate 오름차순 | `KeyError`(필수 열 없음) | `l4/features.py`, `tests/test_pit.py` |
| `add_ttm` | `(q, fields, *, span_days) -> DataFrame` | `<field>_ttm` 열 추가 | — | `l4/features.py::add_ttm`, `tests/test_pit.py` |
| `latest_fresh_rows` | `(qt, asof, *, stale_months) -> DataFrame` | ticker 별 최신 분기 중 신선한 것, index ticker | — | `l4/features.py::latest_rows`, `tests/test_pit.py` |

## 데이터 흐름

- 입력: DuckDB `fundamentals` 테이블(`ticker, calendardate, datekey, dimension` + 재무 필드) 또는 같은 열을 가진 DataFrame. 금액 단위는 스토어 그대로(달러).
- SQL 경로: `q0` 가 `dimension='ARQ' and datekey is not null and calendardate is not null{where_extra}` 행에 `row_number() over (partition by ticker, calendardate order by datekey)` 를 매기고 `q` 가 `rn = 1` 만 남긴다. 호출자가 `window w4 as (partition by ticker order by calendardate rows between 3 preceding and current row)` 를 선언하고, `ttm_window_sql` 이 합과 개수를, `ttm_valid_case_sql` 이 `n = 4 and cd_3back >= calendardate − interval span_days day` 일 때만 값을 남긴다.
- pandas 경로: `pit_quarterly` 가 같은 규칙(ARQ → `datekey ≤ asof` → NaN 날짜 제거 → `ticker, calendardate, datekey` 정렬 → 첫 행)을 적용하고, `add_ttm` 이 `groupby(ticker).rolling(4, min_periods=4).sum()` 과 `shift(3)` 으로 같은 유효성을 계산한다. `latest_fresh_rows` 는 ticker 별 마지막 행 중 `calendardate ≥ asof − stale_months` 만.
- 출력: SQL 문자열, DataFrame.
- PIT: 백테스트 경로에서 `datekey ≤ asof` 컷(SQL 은 `where_extra`, pandas 는 `asof`)과 최초 보고분 규칙이 look-ahead 와 정정치 소급을 막는다. `asof=None` 은 상한 없이 최초 보고분 규칙만 적용한다(백테스트 전체 이력 패널용).

## 불변식·규칙

- `CLAUDE.md` PIT 규약: "`datekey` 기준 적재만 쓰고 `reportperiod` 로 정렬하지 않는다" — 정렬·분할 키는 `calendardate`·`datekey` 뿐이다. 자기이력 백분위·자본 사이클 시계열이 정정치로 왜곡되지 않게 최초 보고분을 쓴다.
- `CLAUDE.md` §2: TTM 은 결측 분기를 0 으로 더하지 않는다(개수 4 요구). 표에 없는 필드는 열을 빼지 않고 전부 NaN 인 `<field>_ttm` 으로 남긴다(하류가 KeyError 대신 조용히 건너뛰지 않게 — 머리말).
- `span_days`·`stale_months` 는 기본값이 없다 — L1 400일, L4 300일처럼 호출자가 근거와 함께 넘긴다(값이 한 곳으로 조용히 수렴하는 것을 막는다).

## 심층 리뷰

- **위험 (VERIFIED)** — SQL 경로와 pandas 경로의 capex 부호가 다르다. SQL 은 `TtmField("capex", "abs(capex)", "capex_ttm", …)` 로 **절댓값**을 합하고, `add_ttm` 은 필드를 그대로 합한다(Sharadar capex 는 음수). 두 경로를 "같은 규칙의 두 구현" 이라고 부르지만 `add_ttm(q, ["capex"], …)` 의 `capex_ttm` 은 음수, SQL 의 `capex_ttm` 은 양수다. 현재 L4 `TTM_FIELDS`(`l4/features.py`)에는 capex 가 없어 드러나지 않지만, 누군가 두 결과를 비교하거나 경로를 바꾸면 부호가 조용히 뒤집힌다. `add_ttm` 이 `TtmField.expr` 를 존중하거나, 독스트링에 "변환 없음" 을 명시해야 한다.
- **위험 (VERIFIED)** — `add_ttm` 은 표에 없는 필드를 **경고 없이** NaN 열로 만든다: `if f not in out.columns: out[f"{f}_ttm"] = np.nan; continue`. 머리말은 이것을 §2 를 지키는 선택(열을 빼면 하류가 조용히 건너뛴다)으로 설명하지만, 결과적으로 "필드 이름 오타·스키마 변경" 이 "TTM 이 전부 결측" 과 구분되지 않는다. 로그 한 줄이나 `KeyError` 옵션이 있으면 두 사실이 갈린다. `Store.fundamentals` 는 같은 상황에서 `SchemaDrift` 를 던진다.
- **위험 (VERIFIED, 전제 조건)** — `add_ttm`·`latest_fresh_rows` 는 입력이 `ticker, calendardate` 로 정렬돼 있다고 가정한다(rolling·`shift(3)`·`tail(1)` 이 행 순서를 쓴다). `pit_quarterly` 출력은 정렬돼 있지만, 함수 자체는 검사하지 않는다. 정렬 안 된 프레임을 넘기면 "4분기 연속" 이 아니라 "아무 4행" 의 합이 TTM 이 된다. `add_ttm` 이 시작에서 `sort_values` 를 하거나 `is_monotonic_increasing` 을 확인하면 막힌다. 인덱스가 유일해야 하는 전제(`reset_index(level=0, drop=True)` 정렬)도 같다.
- **개선 (VERIFIED)** — `first_reported_quarterly_sql` 의 `where_extra`·`select_list`·`from_clause` 는 문자열로 끼워 넣는다. 호출자가 날짜를 `" and f.datekey <= '…'"` 처럼 직접 보간한다. 내부 입력이라 주입 위험은 낮지만, 날짜 형식 오류가 SQL 파서 오류로 늦게 드러난다. `datekey_le: date | None` 같은 형 있는 인자를 받으면 바인딩 파라미터로 바꿀 수 있다.
- **좋은 점** — SQL 문장이 옛 L1 손글씨 SQL 과 공백만 다르다는 것을 텍스트 비교 테스트와 실제 스토어 결과 대조 테스트로 이중 고정했다. `span_days` 에 기본값을 두지 않은 결정이 §1(값의 조용한 수렴 방지)을 코드 수준에서 지킨다.

## 테스트

- `tests/test_pit.py` — SQL 텍스트 동일성 3건, L3 필드·span 명시, `pit_quarterly` 최초 보고분·컷, `add_ttm` 4분기·span, `latest_fresh_rows` 신선도(순수), 실제 스토어로 L1 패널 동일성과 capex TTM 중복 제거(`data` 마커 2건).
- 공백: 정렬 안 된 입력, 표에 없는 필드, SQL 경로와 pandas 경로의 capex 부호 일치 여부를 보는 테스트가 없다.
