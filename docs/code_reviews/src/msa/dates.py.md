# src/msa/dates.py

월말 격자·기준일·날짜 파싱의 단일 구현이다. L1(`fundamentals`·`blocks`·`physical`·`backtest`)·L3(`schema`)·L4(`features`)·CLI·운영이 같은 월말 라벨 규약(pandas `"ME"`)을 쓰도록 모았다.
미 동부 장 마감 기준으로 "지금 존재할 수 있는 마지막 거래일" 을 계산하는 `last_possible_us_session` 도 여기 있다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `DATE_FMT` | `"%Y-%m-%d"` | 상수 | — | 이 파일 안에서만 쓰인다 |
| `DateLike` | `str \| pd.Timestamp \| date` | 타입 별칭 | — | 이 파일 |
| `month_ends` | `(start, end) -> pd.DatetimeIndex` | `[start, end]` 의 `ME` 격자 | pandas 파싱 오류 | `l1/fundamentals.py` |
| `month_end_label` | `(ts) -> pd.Timestamp` | `ts + MonthEnd(0)` | 같음 | `l1/blocks.py` |
| `last_month_end` | `(asof) -> pd.Timestamp` | `asof` 이하의 마지막 월말 | 같음 | **src 에 호출자 없음** — `tests/test_foundation.py` 만 |
| `to_month_end` | `[T: Series\|DataFrame](x) -> T` | `x.resample("ME").last()` | `DatetimeIndex` 아니면 pandas 오류 | `l1/blocks.py`, `l1/physical.py`, `l1/backtest.py` |
| `months_between` | `(a: date, b: date) -> int` | 달력 개월 차(일 무시) | — | `l3/schema.py`, `l4/features.py` |
| `parse_date` | `(s, formats=(DATE_FMT,)) -> date` | `date` | `ValueError`(전부 실패) | `cli.py`, `thesis.py`, `l1/scan.py`, `ops/journal.py`, `pipeline/assemble.py`, `pipeline/run.py` |
| `asof_or_today` | `(s: str \| None) -> date` | 비면 `date.today()`, 아니면 `parse_date(s)` | `ValueError` | `cli.py`, `l5/run.py` |
| `US_CLOSE_HOUR_ET` | `16` | 상수 | — | 이 파일 |
| `last_possible_us_session` | `(now: datetime \| None = None) -> date` | 동부 16시 전이면 전날, 주말이면 금요일로 | — | `l1/scan.py`, `ops/readme_block.py` |

## 데이터 흐름

입력은 문자열·`date`·`Timestamp`·시계열이다. 외부 I/O 는 없고, `last_possible_us_session` 만 `datetime.now(UTC)` 와 `ZoneInfo("America/New_York")`(OS·`tzdata` 의 시간대 DB)를 읽는다.

- `to_month_end`: 임의 주기 → 월말 마지막 관측. 빈 달은 NaN 으로 남기고 앞으로 채우지 않는다(ffill 없음).
- `last_month_end`: 8/23 → 7/31, 8/31 → 8/31.
- PIT: 이 모듈 자체는 PIT 를 판단하지 않는다. 다만 `month_ends` 가 "끝이 월말이 아니면 그 달은 안 들어간다" 는 규약으로 진행 중인 달의 부분 버킷이 백테스트 격자에 섞이지 않게 한다.

## 불변식·규칙

- `CLAUDE.md` §1: `last_possible_us_session` 독스트링이 "규칙은 정의이지 고른 값이 아니다" 라고 적는다(16시 마감·주말은 사실이고 조정 파라미터가 아니다).
- `CLAUDE.md` §2: `parse_date` 는 추정하지 않는다 — 모호한 입력은 호출자가 포맷을 넓혀야 통과한다.
- `docs/10` §2 의 월말 라벨 일치(백테스트 라벨과 `Indicators.bucket_for`)가 이 모듈의 존재 이유다.

## 심층 리뷰

- **개선 (VERIFIED)** — `last_month_end` 는 src 에서 아무도 부르지 않는다. `tests/test_foundation.py` 가 "옛 `l2/drivers.last_month_end` 규약" 이라고 고정하고 있어 남아 있는 것이다(L2 제거 2026-08-23 이후 잔재). 쓰지 않는 공개 함수는 나중에 누군가 다른 규약과 섞어 쓸 여지를 만든다. 유지하려면 "현재 호출자 없음" 을 독스트링에 적는 편이 낫다.
- **위험 (VERIFIED)** — 이 모듈이 "로컬(KST) 달력 날짜와 비교하면 안 된다" 는 이유로 `last_possible_us_session` 을 제공하지만, `src/msa/doctor.py::_check_store` 와 `src/msa/cli.py::_echo_store_lag` 는 여전히 `date.today()`(로컬 날짜)와 스토어 최종일의 달력 일수 차이를 쓴다. 임계값(`STORE_LAG_WARN_DAYS = 4`)이 대부분의 시차를 흡수하지만, 미 공휴일 월요일 다음의 KST 수요일 아침 같은 경우는 거짓 경고가 난다. 같은 문제를 두 가지 방식으로 푼 셈이다.
- **개선 (VERIFIED)** — `asof_or_today` 의 기본값도 로컬 `date.today()` 다. KST 오전에 `--asof` 없이 돌리면 기준일이 미국 기준 "내일" 이다. 스캔 경로는 `l1/scan.py` 가 따로 `last_possible_us_session` 을 쓰므로 영향이 제한적이지만, `l5/run.py`·`msa check` 처럼 `asof_or_today` 를 쓰는 경로는 날짜 라벨이 하루 앞선다.
- **개선 (SUSPECTED)** — `month_end_label` 과 `last_month_end` 는 시각이 붙은 `Timestamp`(예: `2026-08-31 10:00`)를 넣으면 시각을 보존한다. 월말 비교(`me == a`)가 시각 때문에 어긋날 수 있다. 현재 호출자는 날짜만 넘기는 것으로 보인다.
- **좋은 점** — `to_month_end` 가 ffill 하지 않는다는 점을 독스트링과 테스트(`test_to_month_end_keeps_gaps_as_nan_for_series_and_frame`)가 함께 고정한다. 결측 달을 메우면 블록 지표가 조용히 낡은 값을 쓴다.
- **좋은 점** — `last_possible_us_session` 은 `now` 를 주입받아 결정론적으로 테스트된다. 휴장일을 모른다는 한계를 독스트링이 정직하게 적고, 틀리는 방향(경고가 한 번 더)이 안전하다.

## 테스트

- `tests/test_foundation.py` — `month_ends`·`month_end_label`·`last_month_end`·`to_month_end`·`months_between`·`parse_date`.
- `tests/test_dates.py` — `last_possible_us_session` 2건(장중, 주말).
- `tests/test_ops_readme_block.py` — `last_possible_us_session` 사용.
- 공백: `asof_or_today` 의 빈 문자열·공백 문자열 경로, `last_possible_us_session` 의 DST 전환일과 일요일 오후(ET) 경로를 직접 보는 테스트가 없다.
