# src/msa/coerce.py

느슨한 입력(CSV 셀·YAML 값·pandas 셀)을 선택적 스칼라로 바꾸는 함수 모음이다. 기본 규약은 "모르면 None" 이고, 빈 값을 거부해야 하는 호출자는 `require()` 로 예외를 받는다.
L3 계약(`l3/contracts`)·L3 스키마(`l3/schema`)·L5 입력(`l5/inputs`)·운영(`ops/ingest`·`ops/state_files`)·오케스트레이터(`pipeline/run`)의 입력 경계에서 쓰인다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `NA_TOKENS` | `frozenset{"", "na", "nan", "none", "null", "—"}` | 상수 | — | `l5/inputs.py` |
| `opt_str` | `(v) -> str \| None` | None/NaN/공백 → None, 아니면 `str(v).strip()` | 없음 | `l3/contracts.py`, `l5/inputs.py` |
| `opt_float` | `(v) -> float \| None` | 변환되면 값(NaN → None), `NA_TOKENS` → None | 없음 | `l3/contracts.py`, `ops/ingest.py`, `l5/inputs.py` |
| `opt_int` | `(v) -> int \| None` | `int(opt_float(v))` | **`OverflowError`**(무한대) | `l3/contracts.py`, `ops/ingest.py`, `pipeline/run.py` |
| `opt_bool` | `(v) -> bool \| None` | true/1/yes/y → True, false/0/no/n/`""` → False, 모르는 문자열 → None, 그 외 `bool(v)` | 없음 | `l3/contracts.py`, `l5/inputs.py` |
| `opt_date` | `(v, formats=("%Y-%m-%d",)) -> date \| None` | `datetime`/`Timestamp` → `.date()`, `date` 그대로, 문자열은 포맷 순서대로 | 없음 | `l3/schema.py`, `ops/state_files.py` |
| `require` | `(d, key, ctx, exc=ValueError) -> Any` | 값 | `exc`(키 없음·None·공백 문자열·NaN) | `ops/state_files.py` |
| `_is_nan` (비공개) | `(v) -> bool` | 스칼라 NaN 계열(`float nan`·`pd.NaT`·`pd.NA`·numpy NaN) | 없음 | 같은 파일 |

## 데이터 흐름

입력은 임의 값이다. `_is_nan` 이 먼저 결측을 거르고(배열에는 `pd.isna` 를 걸지 않도록 `is_scalar` 확인), 각 함수가 형 변환을 시도한다. 실패는 None 이다. 파일·네트워크 없음.

## 불변식·규칙

- `CLAUDE.md` §2: `require` 독스트링이 "빈 문자열을 통과시키면 `ticker: ""` 같은 행이 필수 필드를 갖춘 것처럼 지나간다" 를 근거로 공백 문자열을 빈 값으로 본다.
- 빈 값과 틀린 값은 다른 일이다 — 모듈 머리말이 "모르면 None" 과 "거부" 를 함수 수준에서 나눈다.

## 심층 리뷰

- **버그 의심 (VERIFIED 경로, SUSPECTED 영향)** — `opt_int("inf")` 는 예외를 던진다. `opt_float("inf")` 는 `float("inf")` 가 NaN 이 아니므로 `inf` 를 돌려주고, `opt_int` 의 `int(x)` 가 `OverflowError` 를 낸다. 모듈의 약속("모르면 None", 아무것도 던지지 않음)이 이 경로에서 깨진다. CSV 에 `inf` 가 섞일 수 있는 곳(`ops/ingest.py` 가 저장된 표를 읽는 경로)이라면 한 셀이 명령 전체를 트레이스백으로 죽인다. `math.isfinite` 검사가 필요하다.
- **개선 (VERIFIED)** — `opt_int(2.7)` 은 `2` 를 돌려준다(버림). 정수여야 할 칸(분기 수·순위)에 소수가 들어온 것은 "모르는 값" 이 아니라 "틀린 값" 일 수 있는데 조용히 잘린다. 적어도 `x != int(x)` 이면 None 으로 보는 편이 "모르면 None" 규약에 맞다.
- **위험 (VERIFIED)** — 빈 문자열의 뜻이 함수마다 다르다. `opt_float("")`·`opt_str("")` 은 None(모름)인데 `opt_bool("")` 은 `False` 다(`_FALSE` 에 `""` 포함). 독스트링에 적혀 있어 의도지만, CSV 의 빈 불리언 칸이 "아니오" 로 읽힌다는 뜻이다. 예컨대 빈 `trusted` 칸이 `False` 로 해석되는 것은 안전 방향이지만, 빈 `verify` 류 칸에서는 사람이 비워 둔 것과 "아니오" 를 구분할 수 없다.
- **개선 (VERIFIED)** — `opt_bool` 은 문자열이 아니면 `bool(v)` 로 떨어진다. `opt_bool(2)`·`opt_bool([0])` 이 True 다. 숫자는 0/1 만 받는 편이 문자열 분기와 대칭이다.
- **좋은 점** — `_is_nan` 이 배열류에 `pd.isna` 를 걸지 않는다(`if` 에서 터지는 고전적 함정). `opt_date` 가 `datetime` 을 `date` 보다 먼저 검사해 `Timestamp` 의 시각을 확실히 떼어낸다.
- **좋은 점** — `require` 가 공백만인 문자열까지 빈 값으로 본다.

## 테스트

- `tests/test_foundation.py::test_coerce_optional_scalars`, `::test_require_message_matches_state_files_req`.
- 공백: `opt_int` 의 `inf`/큰 값 입력, 소수 입력, `opt_bool` 의 비문자열 숫자(2 등) 입력을 보는 테스트가 없다.
