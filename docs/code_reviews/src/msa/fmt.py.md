# src/msa/fmt.py

리포트용 숫자 포맷 세 함수(`pct`·`num`·`ratio`)다. 다섯 모듈이 각자 들고 있던 NaN/None 안전 포맷터를 한 곳으로 모았다.
L1 백테스트·L4 명단·L5 계획서·운영 알림의 출력 단계에서만 쓰이는 표현 계층이다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `pct` | `(x, *, sign=True, na="n/a", nd=1) -> str` | `+12.3%`(sign) 또는 `12.3%`, 결측이면 `na` | 없음 | `ops/alerts.py`, `ops/check.py`, `l5/plan.py`(`fmt.pct`) |
| `num` | `(x, w=6, p=3) -> str` | 고정폭 실수, 결측이면 같은 폭의 `nan` | 없음 | `l1/backtest.py`·`l4/backtest.py`·`l4/structures.py`(`num as _fmt`) |
| `ratio` | `(x, unit="", digits=1) -> str` | `None`/NaN → `n/a`, ±inf → `∞`/`−∞`, 숫자가 아니면 `str(x)` | 없음 | `l4/picks.py` |
| `_nan` (비공개) | `(x) -> bool` | None·NaN·float 변환 불가를 결측으로 | 없음 | 같은 파일 |

## 데이터 흐름

입력은 임의의 스칼라(float·int·numpy 스칼라·None·문자열)다. `_nan` 이 `float(x)` 를 시도해 실패하거나 NaN 이면 결측으로 보고, 아니면 f-string 포맷으로 문자열을 만든다. 단위는 호출자가 넘기는 비율(0.123 = 12.3%)이다. 파일·네트워크 없음.

## 불변식·규칙

- `CLAUDE.md` §2 의 정신(결측을 숫자처럼 보이게 하지 않는다)을 출력 단계에서 지킨다 — 결측은 항상 `n/a`/`nan`/`—` 같은 명시 토큰이 된다.
- `ratio` 의 주석: `-∞` 를 `∞` 로 적지 않는다(방향이 반대인 값이 같아 보이지 않게).

## 심층 리뷰

- **버그 의심 (VERIFIED, 영향 작음)** — `pct` 는 무한대를 걸러내지 않는다. `_nan(float("inf"))` 은 False 이므로 `pct(float("inf"))` 는 `f"{inf:+.1%}"` = `"+inf%"` 를 낸다. `ratio` 는 같은 상황을 `∞` 로 처리하는데 `pct` 만 원시 표기가 새어 나간다. 0 으로 나눈 비율(예: 분모 0 인 낙폭·수익률)이 리포트에 `+inf%` 로 찍힐 수 있다.
- **개선 (VERIFIED)** — `pct(..., sign=False)` 는 `f"{v * 100:.{nd}f}%"` 로 따로 계산한다. `sign=True` 쪽의 `%` 포맷과 반올림 경로가 다르지만 결과는 같다. 일관성 문제일 뿐이다.
- **개선** — `ratio` 는 숫자가 아니면 `str(x)` 를 돌려준다(예: 문자열 `"n/a"`). 의도된 관대함이지만, 실수로 넘어온 dict·list 도 그대로 찍힌다.
- **좋은 점** — 세 함수 모두 예외를 던지지 않아 리포트 렌더링이 한 셀 때문에 죽지 않는다.

## 테스트

- `tests/test_foundation.py::test_fmt_pct_and_num_variants` — `pct`·`num` 변형.
- `tests/test_l4_features.py` — `ratio` 사용.
- 공백: `pct` 의 ±inf 입력, `ratio` 의 `−∞` 분기를 직접 고정하는 테스트가 보이지 않는다.
