# src/msa/l1/physical.py

테마의 실물·가격 참조 시계열(`physical_ref`, 축 1 `unit_series` 의 재료)과 CPI 를 세 소스(ETF 벌크·FRED 캐시·수동 CSV)
에서 같은 모양(월말 `pd.Series`)으로 읽는다. 못 읽은 것은 `missing` 상태와 사유로 돌려주며 빈 값으로 숨기지 않는다.
L1 의 세 번째 입력 단계이고(`blocks._unit_block`·`_block_a` 가 소비), L4 `features.py` 와 CLI 의 FRED 관리 명령도 쓴다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `PhysicalSeries` | `@dataclass(frozen) (symbol, source, kind="?", status="missing", series=None, note="")`, `.ok` | — | — | `l1/blocks.py`, `l4/features.py`, `tests/_synth_l1.py` |
| `read_date_value_csv(path)` | `date,value` CSV → 정렬 시리즈 | `Series` | `StoreError`(열 없음·전부 결측) | 내부(`_read_csv_series` 별칭) |
| `fred_cache_path(symbol)` | `state/physical/fred/<SYMBOL>.csv` | `Path` | — | 내부 |
| `read_fred_cache(symbol)` | 원 주기 그대로, 없으면 None | `Series \| None` | `StoreError` | `cli.py`(FRED 상태·갱신 명령) |
| `write_fred_cache(symbol, series, meta=None)` | CSV + `.meta.json` | `Path` | IO 오류 | 내부 |
| `fetch_fred_to_cache(symbol, *, min_obs=12)` | FRED 다운로드 후 캐시 | `Series` | `MissingApiKey`·`FredError`·네트워크 오류 그대로 | `cli.py` |
| `load_fred_series(symbol, *, allow_fetch=True)` | 캐시 → 없으면 받기 | `PhysicalSeries` | (예외를 `missing` 으로 바꿈) | 내부(`load_ref`, `load_physical`) |
| `load_manual_series(symbol)` | `state/physical/manual/<SYMBOL>.csv` | `PhysicalSeries` | `StoreError`(파일 형식) | 내부 |
| `load_etf_series(symbols, *, prefetched=None)` | 벌크 1회 통과 | `dict[str, PhysicalSeries]` | (`StoreError` 를 `missing` 으로) | 내부 |
| `etf_symbols(themes, *, include_proxy=True)` | 필요한 ETF 심볼 정렬 목록 | `list[str]` | — | `l1/scan.py`, `tests/test_themes.py` |
| `load_ref(ref, *, allow_fetch, etf_prefetched, memo)` | 단일 진입점, `kind` 채움 | `PhysicalSeries` | 수동 CSV 형식 오류 | `l4/features.py`, 내부 |
| `PhysicalBundle` | `(refs: dict[theme, PhysicalSeries], cpi)`, `status_signature()`, `status_table(themes)` | — | — | `l1/blocks.py`, `l1/scan.py`, `tests/_synth_l1.py` |
| `load_physical(themes, *, allow_fetch=True, etf_prefetched=None)` | 전 테마 + CPI | `PhysicalBundle` | 수동 CSV 형식 오류 | `l1/scan.py`(`prepare_inputs`) |

## 데이터 흐름

**입력**

- `state/physical/fred/<SYMBOL>.csv`(+ `.meta.json`) — `paths().fred_cache`, `MSA_STATE` 를 따른다.
- `state/physical/manual/<SYMBOL>.csv` — 사람이 갱신.
- 벌크 `funds.csv.zip` 또는 스토어 `prices`(`etf_prices` 프레임, `closeadj` 열 — `msa.data.store.etf_series`).
- 네트워크: FRED API(`msa.data.fred.FredClient`, `FRED_API_KEY`). `allow_fetch=False` 면 호출하지 않는다
  (백테스트 `load_inputs` 가 그렇게 부른다).
- 선언: `state/themes.yaml` 의 `physical_ref{source, symbol, kind}`, `etf_proxy`·`etf_candidates`.

**변환**

1. `load_physical` — `physical_ref.source == "etf"` 인 심볼을 한 번에 받아 `memo` 에 채운다(벌크 통과 ≈ 12초를 1회로).
2. 테마마다 `load_ref` — `memo` 를 거쳐 소스별 로더, `replace(base, kind=ref.kind)` 로 선언된 종류를 붙인다.
3. 모든 `ok` 시리즈는 `_ok` 에서 `to_month_end`(= `resample("ME").last()`, 빈 달은 NaN)를 거친다.
4. CPI(`CPIAUCSL`)는 FRED 경로로 따로 읽는다.
5. `status_signature()` 가 테마별 상태 + `_cpi` 를 만들어 지표 캐시 유효성 키로 쓰인다(`scan.load_or_build_indicators`).

**출력**: `PhysicalBundle`. 시리즈 단위 변환(실질화·가격 나눗셈·CAGR)은 하지 않는다 — `blocks._unit_block` 의 몫이다.

**PIT**

- **FRED 캐시는 빈티지(ALFRED)가 아니다.** 받은 시점의 정정치 전 이력을 기준월 라벨로 저장한다. 오늘의 스캔 경로
  에서는 "최신 정정치" 라 문제가 아니다(축 1 은 PIT 표의 어느 칸인지 `docs/rules.md` 가 명시하지 않지만, 성격상 외부
  시계열의 오늘 스냅샷이다).
- 백테스트 경로에서는 같은 시리즈가 (a) 정정치이고 (b) 발표일이 아니라 기준월 월말에 놓인다. 이 모듈은 둘 다
  조정하지 않으며 그 사실을 적지도 않는다. 효과는 `blocks.py` 리뷰 심층 1 에서 다룬다.
- 수동 CSV 는 사람이 적은 값 그대로라 정정 여부를 알 수 없다.

## 불변식·규칙

- **§2**: `missing` 과 사유(`note`)를 반드시 돌려준다. `read_date_value_csv` 는 빈 시리즈를 돌려주지 않고 예외를
  던진다. "선언 없음" 과 "선언은 있으나 데이터 없음" 을 `status_table` 이 `NOT_DECLARED` 와 `missing` 으로 가른다.
  ETF 대안 후보의 결측은 `absent_expected=True` 로 예상된 것으로 취급하고, 실제로 쓴 심볼은 `scan` 의 `etf_proxy_used`
  열이 기록한다.
- **§1**: 이 모듈에는 임계가 없다. `fetch_fred_to_cache(min_obs=12)` 는 다운로드 하한이지 판정 임계가 아니다.

## 심층 리뷰

1. **위험 · VERIFIED** — `load_fred_series`: `cached = read_fred_cache(symbol)` 가 있으면 무조건 그것을 쓰고 받지
   않는다. 캐시를 갱신하는 경로는 CLI(`fetch_fred_to_cache`) 하나다. 그런데 지표 캐시의 유효성 키
   `PhysicalBundle.status_signature()` 는 **상태 문자열만**(`{k: v.status …}`) 담는다. FRED CSV 를 새로 받아도 상태는
   `ok → ok` 로 같고, 스토어가 2026-09-10 에서 멈춰 패널 지문도 바뀌지 않으므로 `scan.load_or_build_indicators` 는
   `--force` 없이 **옛 축 1 값을 계속 낸다.** 시그니처에 시리즈 최종일·관측 수(또는 내용 해시)를 넣으면 막힌다.
2. **위험 · SUSPECTED** — `etf_series` 는 `closeadj`(배당·분할 조정)를 쓴다. 상품 ETF 에서 이것은 "가격지수" 가
   아니라 **보유 수익률**이다. `themes.yaml` 은 `USO`(두 테마)·`SLV`·`PPLT`·`GLD`·`DBA`·`CPER` 를 `kind: price` 로
   선언한다. 특히 `USO`·`DBA` 는 선물 롤 비용(콘탱고) 때문에 10년 수익률이 현물 가격 변화와 크게 다르다.
   `kind: price` 폴백은 `동일 구성원 매출 ÷ 가격` 이므로 분모가 현물보다 덜 오르면 실물 물량이 **과대**로 나온다.
   이 선택은 `themes.yaml` 의 것이지만 이 모듈이 `kind=price` 인 ETF 에 대해 경고하지 않는다는 점을 같이 적는다.
3. **개선 · VERIFIED** — `fetch_fred_to_cache` 는 `meta.json` 에 `units`·`frequency` 를 남기지만 아무도 대조하지 않는다.
   `kind`(price/volume/nominal) 와 FRED 단위(예: "Index", "Thousands of Units", "Millions of Dollars")가 맞는지는 머리말이
   "사람이 대조할 재료" 라고만 한다. `themes.yaml` 의 `verify: true` 표시와 이 메타를 잇는 검사가 없다.
4. **좋은 점 · VERIFIED** — `load_etf_series` 가 `etf_prices_or_empty`(사유를 버림) 대신 `etf_prices` 를 직접 불러
   실패 사유를 `note` 에 남긴다. `load_fred_series` 도 예외 타입과 메시지를 `note` 에 적는다 — "왜 없는가" 가 리포트까지 간다.

## 테스트

- 전용 테스트 파일이 없다. `tests/test_themes.py` 가 `etf_symbols` 를, `tests/_synth_l1.py` 가 합성 `PhysicalBundle` 을
  쓴다. `tests/test_l1_blocks.py::test_short_reference_series_is_reported_as_missing_not_ok` 는 `blocks` 쪽 강등을 본다.
- 공백: `read_date_value_csv`(대소문자 열·전부 결측 예외), `load_fred_series` 의 캐시 우선·`allow_fetch=False`·예외→`missing`
  변환, `status_signature` 가 내용 변경을 감지하지 못하는 점, `load_ref` 의 `memo` 재사용 — 전부 테스트가 없다.
