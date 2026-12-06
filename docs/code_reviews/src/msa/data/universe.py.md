# src/msa/data/universe.py

유니버스 필터와 두 가지 데이터 감사다: 보통주 선별(`common_stock`)·2종주 제외(`drop_secondary_class`), 폐지 종목이 가격 이력에 남아 있는지(`audit_delisted_included`), 한 티커가 두 버킷에 속하는지(`audit_duplicate_membership`).
"제외한 종목은 세어서 반환한다" 가 이 모듈의 규약이다. 실제 호출자는 `msa data audit` 과 `themes.py`(category 상수·`count_by`)이고, L1 스캔은 이 함수들이 아니라 `themes.assign_members` 로 유니버스를 나눈다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `count_by` | `(values: Series, *, na_label="(category 없음)") -> dict[str, int]` | 값별 건수(결측은 라벨로) | — | `themes.py`, 같은 파일 |
| `COMMON_STOCK_CATEGORIES` | Domestic/ADR × (기본·Primary·Secondary) 6개 | 상수 | — | `themes.py`, `cli.py` |
| `CANADIAN_COMMON_CATEGORIES` | 캐나다 3개 | 상수 | — | `themes.py`, `cli.py` |
| `SECONDARY_CLASS_CATEGORIES` | Secondary 3개 | 상수 | — | 같은 파일 |
| `UniverseResult` | frozen dataclass(`frame, total_in, excluded_by_category`) + `kept`·`excluded`·`tickers`·`report()` | — | — | `cli.py` |
| `common_stock` | `(meta, *, categories=COMMON_STOCK_CATEGORIES, include_canadian=False) -> UniverseResult` | 보통주만 | `KeyError`(category 열 없음), `ValueError`(빈 목록) | `cli.py`(`data audit`), `tests/test_universe.py`, `tests/test_store_data.py` |
| `drop_secondary_class` | `(universe) -> UniverseResult` | 2종주 제외, 제외 건수 누적 | — | `cli.py` |
| `DelistedCoverage` | frozen dataclass + `ok`·`coverage`·`report()` | — | — | `cli.py` |
| `audit_delisted_included` | `(store, start, end, *, categories=COMMON_STOCK_CATEGORIES, meta=None) -> DelistedCoverage` | 구간 안 폐지 보통주의 가격 존재 여부(전수) | `ShortRead`(액션 0행), `ValueError`(`zip(strict=True)` 길이 불일치는 불가능) | `cli.py`, `tests/test_store_data.py` |
| `DuplicateMembership` | frozen dataclass(`duplicates`) + `ok`·`report()` | — | — | `cli.py` |
| `audit_duplicate_membership` | `(buckets: Mapping[str, Sequence[str]]) -> DuplicateMembership` | 두 버킷 이상에 속한 티커 | — | `cli.py`, `tests/test_universe.py` |

## 데이터 흐름

- 입력: `tickers` 메타 DataFrame(`ticker, category, …`), DuckDB `actions`(`action = 'delisted'`, `date ∈ [start, end]`), `prices`(구간 안 `select distinct ticker`).
- 변환:
  - `common_stock`: `category ∈ allowed` 마스크, 나머지는 `count_by` 로 category 별 건수.
  - `drop_secondary_class`: Secondary 3종을 빼고 건수를 기존 제외 내역에 더한다. `total_in` 은 유지.
  - `audit_delisted_included`: 폐지 액션 티커 → 메타로 category 조회(없으면 `(category 없음)`) → 보통주만 검사 대상, 나머지는 category 별로 `excluded_non_equity` 에 센다 → `Store.tickers_with_prices` 로 존재 확인 → 없는 것 목록.
  - `audit_duplicate_membership`: 티커 대문자화 후 소유 버킷 목록, 2개 이상만.
- 출력: 결과 dataclass. 파일을 쓰지 않는다. 로그 INFO 한 줄씩.
- PIT: 폐지 종목 포함 감사는 자기이력 백분위의 생존 편향(오늘 살아 있는 종목만으로 10년 분위를 계산하면 "역사적으로 싸다" 가 자동으로 나옴)을 막기 위한 것이다(`docs/01` §5).

## 불변식·규칙

- `CLAUDE.md` §2: 제외한 것은 category 별로 세어 **반환값**으로 돌려준다(로그는 상류로 안 올라간다). 빈 category 목록은 "전부 거름" 이 되므로 예외. 결측 category 는 라벨을 붙여 센다.
- `docs/08` §2 정정: 문서가 적은 두 category 만 쓰면 Primary/Secondary 3,920 종목이 조용히 사라진다는 실측을 근거로 Class 변종을 포함한다. "유니버스에서 빼는 것과 집계에서 빼는 것은 다른 결정이다"(Secondary 는 집계 단계에서만 뺀다).

## 심층 리뷰

- **위험 (VERIFIED)** — 이 모듈과 실제 스캔이 다른 유니버스를 쓴다. `common_stock` 과 `audit_delisted_included` 는 기본으로 캐나다 보통주를 빼는데(`include_canadian=False`, 검사 모집단 `COMMON_STOCK_CATEGORIES`), `src/msa/themes.py::MEMBER_CATEGORIES` 는 캐나다를 포함해 스캔 버킷에 넣는다. 결과적으로 `msa data audit` 의 폐지 포함 감사는 스캔 유니버스의 캐나다 구성원을 검사하지 않고, 그 사실은 `excluded_non_equity` 에 "캐나다 상장" 으로 세어질 뿐 "검사 대상 밖(펀드류)" 라는 보고 문구(`DelistedCoverage.report`)에 섞인다. 감사 대상과 스캔 대상이 같아야 한다는 `themes.py` 머리말의 원칙과 어긋난다.
- **위험 (VERIFIED)** — `audit_delisted_included` 는 메타의 중복 티커를 조용히 합친다: `cat_of = dict(zip(meta["ticker"], meta["category"]…, strict=True))`. 같은 티커가 두 행이면(티커 재사용 등) 마지막 행의 category 가 이긴다. `strict=True` 는 길이만 검사한다. 중복 티커 수를 세어 보고하는 편이 §2 에 맞다.
- **개선 (VERIFIED)** — `DelistedCoverage.report()` 는 `excluded_non_equity` 합계를 "검사 대상 밖(펀드류)" 로 적지만, 독스트링이 말하듯 이 딕셔너리에는 펀드류뿐 아니라 우선주·캐나다·category 없음도 들어간다. CLI 가 category 별 내역을 따로 찍어 정보는 남지만, 한 줄 요약의 라벨이 사실보다 좁다.
- **개선 (VERIFIED)** — `audit_delisted_included` 는 `Store.actions(kinds=["delisted"], …, min_rows=1)` 만 본다. 이탈 액션은 `EXIT_ACTIONS`(`bankruptcyliquidation`·`acquisitionby`·`mergerto`·`regulatorydelisting`·`voluntarydelisting` 포함) 여섯 종인데, 인수·합병으로 사라진 종목이 `delisted` 액션을 따로 갖지 않는다면 감사 모집단에서 빠진다. Sharadar 가 모든 이탈에 `delisted` 를 함께 주는지 실측 근거가 코드나 독스트링에 없다(SUSPECTED).
- **좋은 점** — 검사 모집단을 보통주로 한정한 이유(폐지 ETF 1,982종이 `prices` 에 원래 0행이라 감사가 늘 실패하고, 늘 실패하는 관문은 무시된다)와 그 대가(뺀 것을 category 별로 센다)가 함께 적혀 있다. `tickers_with_prices` 로 행을 끌어오지 않고 존재만 묻는다.

## 테스트

- `tests/test_universe.py`(8개) — 보통주 유지와 제외 건수, Class 변종 유지, 캐나다 기본 제외·선택 포함, 결측 category 라벨, 2종주 제외 누적, 빈 목록 오류, 중복 소속 탐지·통과.
- `tests/test_store_data.py` — 실제 스토어로 `common_stock`·`audit_delisted_included`(`data` 마커).
- 공백: 메타 중복 티커, 캐나다 구성원의 폐지 감사 누락, `delisted` 액션 없이 다른 이탈 액션만 가진 종목을 보는 테스트가 없다.
