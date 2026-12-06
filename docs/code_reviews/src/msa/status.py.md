# src/msa/status.py

계층 사이에 문자열로 오가는 상태값을 `StrEnum` 네 개로 한 곳에 정의한다. 값은 저장된 CSV/JSON(`axis1_status`·`status` 열)과 `docs/` 표기가 이미 쓰는 문자열 그대로다.
L1(축 1 상태), L4(재무 가용성), 운영(알림 배달 결과)이 공유하는 어휘 모듈이다.

## 공개 인터페이스

| 이름 | 값 | 추가 멤버 | 사용처 |
|---|---|---|---|
| `SeriesStatus` | `ok`·`missing` | — | `l1/blocks.py`, `l1/physical.py` |
| `Axis1Status` | `ok_external`·`ok_fallback`·`data_missing`·`not_declared` | `is_ok` 프로퍼티 → `OK_EXTERNAL`/`OK_FALLBACK` 이면 True | `l1/blocks.py`, `l1/physical.py`, `l1/scan.py`, `l1/scoreboard.py`, `l3/contracts.py`, `l3/schema.py` |
| `FundStatus` | `ok`·`stale`·`none` | — | `l4/features.py` |
| `DeliveryStatus` | `sent`·`partial`·`failed`·`not_configured`·`nothing_to_send`·`suppressed` | — | `ops/alerts.py`, `pipeline/daily.py` |

아무것도 던지지 않는다.

## 데이터 흐름

선언 모듈이다. `StrEnum` 이라 `== "ok"` 비교·`str()`·`json.dumps` 가 평문 문자열과 같게 동작하고, 그래서 저장된 산출물과 바이트 단위로 호환된다(`msa ops reproduce` 의 바이트 대조가 깨지지 않는다).

## 불변식·규칙

- 독스트링: "새 값을 만들 때는 여기 추가하고, 문자열 리터럴을 다른 모듈에 두지 않는다." 강제하는 린트는 없다.
- `CLAUDE.md` 번호 규칙과 직접 대응하지 않는다.

## 심층 리뷰

사소한 파일이다(49줄).

- **개선 (VERIFIED)** — "리터럴을 다른 모듈에 두지 않는다" 는 약속을 지키는 장치가 없다. 예컨대 `src/msa/cli.py` 의 `check` 는 `res.status == "not_configured"`·`res.status == "suppressed"` 로 리터럴을 비교한다. `StrEnum` 이라 동작은 같지만, 값 하나의 철자를 바꾸면 이런 비교는 조용히 False 가 된다. `DeliveryStatus.NOT_CONFIGURED` 로 바꾸면 타입 검사가 잡는다.
- **좋은 점** — `Axis1Status.is_ok` 가 "OK 계열" 판정을 한 곳에 둔다.

## 테스트

- `tests/test_foundation.py::test_status_values_are_the_existing_strings` — 문자열 값을 고정한다.
- 공백: 다른 모듈에 남은 상태 문자열 리터럴을 찾는 검사는 없다.
