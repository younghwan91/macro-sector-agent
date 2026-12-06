# src/msa/themes.py

테마 버킷 정의 `state/themes.yaml` 의 로더·스키마 검증과 티커 → 테마 구성원 배정 규칙의 단일 구현이다. `scripts/audit_themes.py` 와 L1 스캐너가 같은 규칙을 쓰도록 한 곳에 둔다.
L1 블록 가중치 `BLOCK_WEIGHTS`(cycle_class 8개 × 블록 6개)의 선언 위치이기도 하다. L1·L3·L4·L5·백테스트·`data audit` 모두 이 모듈로 유니버스를 나눈다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `EXCLUDED_LABELS` | `frozenset({"Shell Companies"})` | 상수 | — | `l1/scan.py` |
| `CYCLE_CLASSES` | 8개 문자열 튜플 | 상수 | — | `l1/backtest.py`, `l2/regime.py`, `l4/backtest.py`, 테스트 |
| `PHYSICAL_SOURCES`·`PHYSICAL_KINDS` | `("etf","fred","manual")`·`("price","volume","nominal")` | 상수 | — | 같은 파일 |
| `MEMBER_CATEGORIES` | `COMMON_STOCK_CATEGORIES + CANADIAN_COMMON_CATEGORIES` | 상수 | — | `l1/scan.py` |
| `ThemeSpecError` | `(RefusedInput, ValueError)` | — | — | `tests/test_foundation.py`; `load_themes` 경유 전 계층 |
| `PhysicalRef` | frozen dataclass(`source, symbol, kind, verify=False`) | — | — | `l1/physical.py` |
| `Theme` | frozen dataclass(+`etf_candidates`·`axis1_declared` 프로퍼티) | — | — | `l1/physical.py`, `l4/features.py`, `l5/run.py`, 테스트 |
| `ThemeSet` | frozen dataclass(`themes, schema_version, defaults`) + `by_id`·`ids`·`get` | — | `get` 은 `KeyError` | `l1/*`, `l4/backtest.py`, `l5/run.py` |
| `load_themes` | `(path=None) -> ThemeSet` | 검증된 테마 집합 | `ThemeSpecError`; YAML 문법 오류는 `yaml.YAMLError`; `min_constituents` 가 정수가 아니면 `ValueError` | `cli.py`, `data/fred.py`, `l1/scan.py`, `l3/contracts.py`, `l4/backtest.py`, `l4/picks.py`, `l4/structures.py`, `l5/run.py`, `pipeline/daily.py`, 테스트 |
| `Membership` | frozen dataclass(`frame, total_universe, unassigned, excluded_shell, excluded_non_member_category, meta`) + `members`·`by_theme`·`counts`·`report` | — | — | `l1/fundamentals.py`, `l1/panel.py`, `l1/scan.py`, `l4/backtest.py`, `l4/features.py` |
| `assign_members` | `(themes, meta, *, member_categories=MEMBER_CATEGORIES) -> Membership` | 배정 결과 + 제외 건수 | `KeyError`(필수 열 없음) | `cli.py`(`data audit`), `membership_from_store`, `tests/test_l4_data.py`, `tests/test_themes.py` |
| `membership_from_store` | `(store, themes, *, min_rows=None) -> Membership` | 스토어 메타로 배정 | `ShortRead`(메타 행 부족) | `l1/scan.py`, `l3/contracts.py`, `l4/backtest.py`, `l4/picks.py`, `l4/structures.py`, `tests/test_pit.py`, `tests/test_store_contract.py` |
| `BLOCK_WEIGHTS` | `dict[cycle_class, dict[A..F, float]]` | 선언값 | 임포트 시 `assert`(합 1, 키 집합 일치) | `l1/scoreboard.py`, 테스트 |

## 데이터 흐름

- 입력: `state/themes.yaml`(`paths().themes_yaml`, 최상위 `themes` 필수, 선택 `defaults`·`schema_version`), DuckDB `tickers` 테이블의 `ticker, category, industry, is_delisted`(+ `name, sector, siccode, location`)를 `Store.tickers_meta(min_rows=store.tickers_min_rows())` 로.
- 변환:
  1. `load_themes`: `load_yaml_mapping(err=ThemeSpecError)` → 레코드마다 `_parse_theme`(id·`cycle_class` 허용값·`industry_match`/`include_tickers` 중 하나 이상·`physical_ref` 의 `source`/`symbol`/`kind` 필수) → 중복 id 거부 → industry 라벨·include 티커가 두 버킷에 있으면 거부.
  2. `assign_members`: 티커 대문자화 → `category ∈ member_categories` 만 유니버스(나머지는 category 별로 센다) → include 우선, 없으면 `industry_match` 라벨로 배정 → `Shell Companies` 는 include 가 아니면 배정 안 함 → `exclude_tickers` 는 라벨 매칭만 되돌린다(include 는 못 되돌린다).
- 출력: `ThemeSet`, `Membership`(배정 프레임 `ticker, theme, industry, is_delisted, category` + 미배정·Shell·비구성원 category 건수 + 원 메타). 파일을 쓰지 않는다.
- PIT: 배정은 **현재** `tickers` 메타의 industry 라벨로 한다. 백테스트 경로에서도 같은 함수를 쓰므로, 과거 시점의 산업 분류가 오늘 라벨로 소급된다(아래 리뷰).

## 불변식·규칙

- `CLAUDE.md` §2: `Membership` 이 몇 개가 왜 빠졌는지를 반환값으로 돌려준다(로그만이 아님). `physical_ref.kind` 가 없으면 로드 시점에 거부 — "가격을 물량으로 쓰면 축 1 이 조용히 틀린다".
- `CLAUDE.md` §1: `BLOCK_WEIGHTS` 주석 "선언값이다. 데이터에 맞춰 바꾸지 않는다". 합이 1 인지와 키 집합을 임포트 시점 `assert` 로 확인한다.
- `docs/01` 감사 규칙과 같은 배정 규칙 — 감사가 통과한 유니버스와 스캔 유니버스가 같아야 한다(머리말).
- `Theme.etf_candidates`: 설정에 적힌 순서를 따를 뿐 고르지 않는다(§1).

## 심층 리뷰

- **위험 (VERIFIED)** — 유니버스 정의가 두 곳에서 다르다. 이 모듈의 `MEMBER_CATEGORIES` 는 **캐나다 보통주를 포함**하지만(`COMMON_STOCK_CATEGORIES + CANADIAN_COMMON_CATEGORIES`), `src/msa/data/universe.py::common_stock` 은 기본으로 캐나다를 빼고(`docs/01` §6-3 "순수 해외 상장은 범위 밖"), `audit_delisted_included` 의 검사 모집단도 캐나다를 뺀다. `msa data audit` 의 [1] 은 "제외한 캐나다" 를 찍는데 [3] 의 중복 소속 검사와 실제 스캔(`assign_members`)은 캐나다 종목을 버킷에 넣는다. 결과적으로 캐나다 구성원의 폐지 종목 포함 여부는 감사되지 않는다. 머리말 0번 항목("감사 스크립트의 `LIKE '%Common Stock%'` 와 같다")은 감사 스크립트와는 맞지만 `data/universe` 와는 어긋난다.
- **위험 (VERIFIED)** — `include_tickers` 에 적힌 티커가 메타에 없거나 구성원 category 가 아니면 **아무 기록 없이** 배정되지 않는다. category 필터가 include 보다 먼저 걸리고(`uni = df.loc[cat_ok]`), `includes` 맵은 `uni` 에만 적용된다. 사람이 명시적으로 넣은 종목이 빠진 사실은 `Membership` 의 어느 건수에도 나타나지 않는다(§2: 요청한 것보다 적게 받으면 세어서 알린다).
- **위험 (VERIFIED, 문서화된 한계)** — `assign_members` 는 오늘의 `tickers.industry` 로 배정한다. 백테스트(`l4/backtest.py` 의 `membership_from_store(store, themes)`)도 같은 함수를 쓰므로 과거 구간의 테마 구성원이 **오늘의 산업 라벨**로 정해진다. `docs/backtest-l1.md` 와 `docs/02` §9 가 "구성원은 오늘의 분류를 전 구간에 소급한다" 고 이미 적고 있어 숨긴 것은 아니다. 다만 `CLAUDE.md` PIT 규약은 "코드가 어느 경로에서 호출됐는지 명시" 를 요구하는데, 이 함수에는 백테스트 경로에서의 소급이라는 표시가 없다(독스트링·인자 어디에도). 몇 달 뒤 누가 이 함수를 PIT 안전하다고 여기고 다른 백테스트에 쓸 수 있다.
- **개선 (VERIFIED)** — `BLOCK_WEIGHTS` 의 무결성 검사가 `assert` 다. `python -O` 로 돌리면 사라진다. 테스트(`test_block_weights_sum_to_one`)가 같은 검사를 하므로 실해는 작지만, 모듈 머리의 `assert` 는 런타임 보호라기보다 문서다. 또 이 가중치는 `msa.basis` 레지스트리 밖이다 — 근거는 `docs/02` §7 표가 문장으로 진다.
- **개선 (VERIFIED)** — 오류 형이 일관되지 않다. `_parse_theme` 의 `int(minc)` 는 `ValueError`, `spec["themes"]` 가 리스트가 아니라 매핑이면 키 문자열을 레코드로 순회해 `AttributeError`, `ThemeSet.get` 은 `KeyError` 를 낸다. 셋 다 `ThemeSpecError`(→ CLI 종료 코드 1 과 메시지)가 아니라 트레이스백이 된다.
- **개선 (VERIFIED)** — `Theme` 정의 중간(필드 `etf_proxy_alt` 와 `physical_ref` 사이)에 `etf_candidates` 프로퍼티가 끼어 있다. dataclass 필드 순서에는 영향이 없지만 읽는 사람이 필드 목록을 놓친다.
- **좋은 점** — `exclude_tickers` 가 include 를 되돌리지 못하게 한 우선순위(`theme_by_inc.isna()` 조건)가 명확하고 테스트(`test_assign_members_rules`)로 고정돼 있다. industry 라벨·include 티커의 단일 소유를 로드 시점에 강제해 중복 소속을 구조적으로 막는다.

## 테스트

- `tests/test_themes.py` — 실제 `themes.yaml` 로드, `kind` 필수, `physical_ref: null` 허용, 중복 라벨 거부, 모르는 cycle_class 거부, 가중치 합, 배정 규칙, `etf_candidates` 순서·중복 제거, 은퇴한 프록시.
- `tests/test_l4_data.py`·`tests/test_pit.py`·`tests/test_store_contract.py` — 실제 스토어로 배정(`data` 마커).
- 공백: 메타에 없는 include 티커, 비구성원 category 의 include 티커, YAML 문법 오류, 캐나다 구성원이 감사 모집단 밖에 있다는 사실을 보는 테스트가 없다.
