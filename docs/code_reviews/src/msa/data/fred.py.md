# src/msa/data/fred.py

FRED 어댑터다. L1 축 1(단위 수요)의 실물 참조(`themes.yaml` 의 `physical_ref.source == "fred"`)와 실질화에 쓰는 CPI(`CPIAUCSL`)만 받는다. L2 거시 DAG 의 드라이버 24종은 2026-08-23 제거됐다.
응답 파싱·지연 계산·주기 추론·개정 판정은 순수 함수이고, HTTP 는 `FredClient` 만 탄다. 실제 캐시 적재는 `l1/physical.py::fetch_fred_to_cache` 가 이 클라이언트로 한다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `FRED_BASE` | `"https://api.stlouisfed.org/fred"` | 상수 | — | 같은 파일 |
| `L1_SERIES` | `("CPIAUCSL",)` | 상수 | — | `cli.py`, `tests/test_fred_live.py` |
| `l1_series` | `(themes=None) -> tuple[str, ...]` | CPI + FRED 실물 참조 심볼, 순서 보존·중복 제거 | `ThemeSpecError` 등 `load_themes` 예외 | `cli.py`(`data status`·`fred-lag`·`fred-fetch`), `measure_all` |
| `FredError` | `(MsaError, RuntimeError)` | — | — | 같은 파일, `cli.py`(간접) |
| `Observation`·`SeriesMeta`·`LagMeasurement` | frozen dataclass | — | — | 같은 파일, 테스트 |
| `parse_observations` | `(payload) -> list[Observation]` | `"."`·빈 값은 `value=None` | `FredError`(`observations` 키 없음), `ValueError`(숫자 아님), `KeyError`(`date` 없음) | `FredClient.observations`, `tests/test_fred.py` |
| `parse_series_meta` | `(payload) -> SeriesMeta` | 메타 | `FredError`(비었음), `KeyError` | `FredClient.series_meta`, 테스트 |
| `lag_days` | `(latest_observation, as_of) -> int` | 일수 | — | `measure_release_lag`, 테스트 |
| `infer_frequency` | `(observations) -> str` | `D/W/M/Q/A/unknown`(간격 중앙값) | — | `measure_release_lag`, 테스트 |
| `detect_revision` | `(original, vintage, *, tolerance=1e-9) -> (bool, str)` | 개정 여부와 예시 | — | `measure_release_lag`, 테스트 |
| `FredClient` | `(api_key=None, *, timeout=30.0)` 컨텍스트 매니저 + `series_meta`·`observations(series_id, *, start, end, realtime, min_obs=1)`·`measure_release_lag`·`measure_all` | — | `MissingApiKey`(생성 시), `FredError`(HTTP ≥400·관측 부족), **`httpx` 네트워크 예외는 그대로** | `cli.py`(`fred-lag`), `l1/physical.py`, `tests/test_fred_live.py` |

## 데이터 흐름

- 입력: `FRED_API_KEY`(`config.fred_api_key`), `state/themes.yaml`(`l1_series`), 네트워크 `GET https://api.stlouisfed.org/fred/series` · `/series/observations`(쿼리 `series_id`, `api_key`, `file_type=json`, 선택 `observation_start/end`, `realtime_start/end`).
- 변환: JSON → `Observation(date, value)`(결측 `"."` 은 None, 0.0 이 아님). `measure_release_lag` 는 메타·전체 관측을 받아 최신 관측일과 기준일의 일수 차, 주기(메타 우선, 없으면 추론), `vintage_date` 가 있으면 ALFRED 빈티지와 값 비교.
- 출력: dataclass. 이 모듈은 파일을 쓰지 않는다(캐시 CSV 는 `l1/physical.py` 가 `state/physical/fred/<SYMBOL>.csv` 에 쓴다).
- 단위: 시리즈 고유 단위(`SeriesMeta.units`). `lag_days` 는 달력일이며 "최신 관측이 오늘 이미 발표돼 있다" 는 가정 위에 있어 월간 시리즈에서는 최대 한 주기 과대평가된다(독스트링).
- PIT: 기본 관측치는 **최신 빈티지**(개정 반영)다. 시점별 값은 `realtime` 인자(ALFRED)로만 받는다. L1 의 CPI 실질화가 백테스트 경로에서 최신 빈티지를 쓰는지는 이 모듈 밖(`l1/physical.py`)의 결정이다.

## 불변식·규칙

- `CLAUDE.md` §2: 키가 없으면 던진다(`MissingApiKey`) — 축 1 이 `data_missing` 인 이유가 "키 없음" 인지 "시리즈 없음" 인지 구분되게. `observations` 키 없는 응답은 빈 목록이 아니라 예외. `min_obs` 미만이면 예외. `measure_all` 은 실패 시리즈를 삼키지 않고 모아서 올린다. `l1_series` 는 테마 정본을 못 읽으면 예외(조용히 빠진 목록을 돌려주지 않음).
- 결측 `"."` 을 0.0 으로 읽지 않는다(국면 판정이 조용히 틀어진다).

## 심층 리뷰

- **버그 의심 (VERIFIED — 보안)** — API 키가 로그로 샌다. `_get` 은 `params.update(api_key=self.api_key, file_type="json")` 로 키를 **쿼리 문자열**에 싣는다. 저장소가 고정한 httpx 0.28.1 은 요청마다 `logger.info('HTTP Request: %s %s …', request.method, request.url, …)` 를 남기고, `src/msa/cli.py::_setup_logging` 이 루트 로거를 INFO 로 열므로 `msa data fred-fetch`·`fred-lag`·FRED 를 받는 `msa scan` 은 `…&api_key=<키>&…` 가 박힌 URL 을 stderr 에 찍는다. 코드 경로를 따라 확인했고 실행하지는 않았다. FRED API 는 키를 쿼리로만 받으므로 URL 에서 뺄 수 없다 — httpx 로거 레벨을 WARNING 으로 올리는 것이 근본 대책이다(`cli.py` 리뷰에 같은 관찰).
- **위험 (VERIFIED)** — 오류 메시지에 응답 본문이 들어간다: `raise FredError(f"FRED {path} {r.status_code}: {r.text[:300]}")`. FRED 의 오류 본문은 보통 키를 되풀이하지 않지만, 프록시·게이트웨이 오류 페이지가 요청 URL 을 본문에 담는 경우가 있어 키가 예외 메시지로 새어 나갈 수 있다(SUSPECTED).
- **위험 (VERIFIED)** — 네트워크 예외(`httpx.ConnectError`·`ReadTimeout`)는 `FredError` 로 감싸지 않는다. `measure_all` 은 `except FredError` 만 모으므로 시리즈 하나의 타임아웃이 나머지 실측 전체를 중단시키고, `MsaError` 가 아니라서 `cli_guard` 를 지나 트레이스백이 된다. `r.json()` 의 디코드 오류도 같다. 재시도·백오프도 없다.
- **개선 (VERIFIED)** — `parse_observations` 는 값이 숫자가 아니면(`"N/A"` 등 `"."` 외 결측 표기) `float(raw)` 의 `ValueError` 로 죽는다. FRED 가 `"."` 만 쓰는 것이 확인된 사실이라면 맞는 동작이지만, `FredError` 로 감싸 시리즈 id 를 메시지에 넣으면 진단이 쉬워진다.
- **개선 (VERIFIED)** — `l1_series` 는 `getattr(t, "physical_ref", None)` 로 오리 타이핑을 하고 `t.physical_ref.source == "fred"` 를 본다. `themes.PhysicalRef` 가 로드 시점에 `source` 를 검증하므로 문제는 없다.
- **좋은 점** — "모른다" 를 값으로 남긴다: 빈티지를 안 주면 `revised=None`("미측정"). `detect_revision` 이 결측 값을 건너뛰고 첫 차이 예시를 남긴다. 순수 함수와 HTTP 계층의 분리로 네트워크 없이 대부분이 테스트된다.

## 테스트

- `tests/test_fred.py`(12개) — `l1_series` 구성, 결측 `"."` → None, 오류 응답 예외, 빈 관측 목록 구분, 메타 파싱·빈 메타 예외, `lag_days`, `infer_frequency`(적은 점 포함), `detect_revision` 세 경우.
- `tests/test_fred_live.py` — 실제 FRED(`net` 마커, 키 없으면 skip).
- `tests/test_demo.py` — 데모가 키가 있어도 FRED 를 부르지 않음.
- 공백: HTTP 오류·타임아웃 시 예외 형, `measure_all` 의 부분 실패, **로그에 키가 남지 않는지**를 보는 테스트가 없다.
