# src/msa/l4/risk.py

설계 §9.3 의 P4 리스크 매니저와 PM 이다. 트리아지 점수(J·C·R)를 바꾸지 않고, 이미 정렬된 행 위에 **집중 경고**를 달고 테마별 **표시 슬롯**을 나눈다.
파이프라인에서는 L4 산출(`picks`)과 트리아지(`msa.triage`) 다음, 일간 다이제스트 조립 단계에 붙는다. 유일한 운영 호출자는 `pipeline/daily.py` 의 `_risk_block` 이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `Warning_` | frozen dataclass(`kind`, `text`) | — | — | 이 파일, 테스트 |
| `concentration_warnings` | `(rows, clusters, *, window=5)` | `list[Warning_]`(`theme_concentration`·`cluster_concentration`·`cluster_unknown`) | — | `review`, `tests/test_l4_risk.py` |
| `slot_budget` | `(theme_trust, *, slot_min=1, slot_max=5)` | `dict[theme, int]` | — | `review`, 테스트 |
| `apply_slots` | `(rows, budget)` | `(inside, outside)` — 합치면 입력과 같다 | — | `review`, 테스트 |
| `review` | `(rows, clusters, *, partition, window=5)` | `{partition, n, warnings, slot_budget, shown, deferred, note}` | — | `pipeline/daily.py::_risk_block`, `tests/test_l4_risk.py`, `tests/test_hedge_fund_invariants.py` |
| `theme_clusters` | `(themes)` | 테마 → `correlation_cluster` | — | `pipeline/daily.py`, 테스트 |
| `declared_constants` | `()` | 선언값 dict | — | `pipeline/daily.py`, 테스트 |
| 상수 | `CONCENTRATION_WINDOW = 5`, `CONCENTRATION_FRACTION = 0.6`, `SLOT_MIN = 1`, `SLOT_MAX = 5` | — | — | `basis.py`(근거 등록), 테스트 |

## 데이터 흐름

- 입력:
  - `rows` — `triage.score_digest` 가 만든 `TriageRow` 를 `asdict` 한 dict 목록(`ticker, theme, partition, triage, j, c, r, note`). 정렬은 구획 → triage 내림차순이다.
  - `clusters` — `state/themes.yaml` 의 `correlation_cluster`(`theme_clusters(load_themes())`).
  - 스토어를 읽지 않는다. 오늘의 경로 전용이다(백테스트에서 쓰이지 않는다).
- 변환 (`review`):
  1. `partition` 이 같은 행만 고른다.
  2. 테마마다 **처음 나온 행**의 `j` 를 그 테마의 신뢰도로 잡는다.
  3. `slot_budget`: `slot_min + floor(clip(j, 0, 1) · (slot_max − slot_min))`, `j is None` 이면 `slot_min`.
  4. `apply_slots`: 순서대로 테마별 카운터가 상한에 닿을 때까지 `inside`, 그 뒤는 `outside`.
  5. `concentration_warnings`: 상위 `window` 행에서 한 테마의 비율이 0.6 을 넘으면 경고, 군집을 아는 행 중 한 군집의 비율이 0.6 을 넘고 2개 이상이면 경고, 군집을 모르는 테마는 별도 경고로 나열.
- 출력: `daily.json`/다이제스트의 `risk` 블록. `shown`·`deferred` 는 ticker 목록이다.

## 불변식·규칙

- **점수 불변**: 어느 함수도 입력 행을 수정하지 않는다(`dict(r)` 사본을 만든다). `tests/test_hedge_fund_invariants.py::test_risk_review_changes_no_score_at_all` 이 지킨다.
- **§2 (지우지 않는다)**: `apply_slots` 의 `inside + outside == rows` 가 불변식이다. 군집을 모르는 테마는 집중 계산에서 빼되 `cluster_unknown` 경고로 이름을 나열한다.
- **§1 (선언값)**: `CONCENTRATION_FRACTION = 0.6` 에 근거가 없다고 주석이 스스로 밝힌다. 가격 상관을 계산하지 않고 선언된 군집을 쓰는 이유(창 선택이 곧 자유도)도 적혀 있다. `basis.py` 에 등록돼 있다.
- **§4**: 종목을 고르지 않는다. 표시 순서를 나눌 뿐이다.
- **§8**: 자본 배분이 아니라 표시 슬롯이라고 docstring 이 명시한다.

## 심층 리뷰

1. **버그 의심 · VERIFIED — 테마 슬롯 예산이 그 테마 첫 종목의 종목 노트에 좌우된다.**
   `review` 는 `if theme not in trust: trust[theme] = r.get("j")` 로 테마마다 첫 행의 `j` 를 쓴다. 그런데 `triage.score_digest` 의 행 `j` 는 `blend_ticker_trust(j_value, notes.get(ticker))` 로 **종목별** J(= 0.5·J_theme + 0.5·J_ticker)다(`src/msa/triage.py`). 따라서 triage 1위 종목에 `breaking` 노트(0.20)가 붙으면 그 테마 전체의 슬롯이 줄고, `intact`(1.00)면 늘어난다. 모듈 docstring 은 "슬롯 예산은 J(판정 신뢰도)에 비례 — 잘 아는 테마에 더 많은 슬롯" 이라고 테마 단위 J 를 전제한다. 설계 §9.3 의도대로라면 테마 J(`J_theme`)를 따로 받아야 한다. 점수를 바꾸지는 않지만 `shown`/`deferred` 분할이 종목 노트에 의해 간접적으로 움직인다.
2. **위험 · VERIFIED — `slot_budget` 은 `j` 가 NaN 이면 최대 슬롯을 준다.**
   `max(0.0, min(1.0, j))` 에서 `min(1.0, nan)` 은 `1.0` 을 돌려준다(`nan < 1.0` 이 거짓이므로 첫 인자가 남는다). 따라서 NaN 은 `slot_max` 가 된다. docstring 은 "계산 불가는 `slot_min` — 잘 아는 것처럼 대접하지 않는다" 고 하므로 의도와 반대다. 지금 `triage` 는 계산 불가를 `None` 으로 내므로 실제 발생 여부는 SUSPECTED 이고, 코드 경로는 VERIFIED 다.
3. **개선 · VERIFIED — 집중 경고가 행의 `theme` 키 부재를 `"None"` 테마로 센다.**
   `str(r.get("theme"))` 은 키가 없으면 `"None"` 이 되어 여러 행이 한 가짜 테마로 묶일 수 있다. 같은 모듈이 군집에 대해서는 "모르는 것을 같은 군집으로 묶으면 가짜 집중" 이라며 막았는데, 테마에는 같은 방어가 없다. 트리아지 행은 항상 `theme` 을 가지므로 현재 피해는 없다.
4. **좋은 점 · VERIFIED** — `_fraction` 은 `if total` 로 0 나눗셈을 막고, 정렬 키 `(-frac, name)` 으로 경고 순서가 결정론이다. 군집 경고는 `count > 1` 을 요구해 단일 종목으로 경고가 나지 않는다.
5. **좋은 점 · VERIFIED** — 슬롯 하한 1 의 근거(판별을 통과한 테마를 화면에서 지우는 것은 L3 게이트의 몫)가 상수 옆에 적혀 있다.

PIT·NaN 랭킹은 이 모듈과 무관하다. 순서는 입력 순서를 그대로 보존한다.

## 테스트

- `tests/test_l4_risk.py` (16개): 테마·군집 집중, 미상 군집 보고, 단일 행, 분산된 명단, J 비례 슬롯, 슬롯 0 불가, J 계산 불가 → 최소, 미루되 지우지 않음, 상대 순서 보존, 점수 불변, 반환 모양, 다른 구획 무시, 트리아지 점수 동일성, 군집 출처, 선언값.
- `tests/test_hedge_fund_invariants.py`: `test_risk_review_changes_no_score_at_all`, `test_pm_slots_never_drop_anyone`, `test_none_of_the_new_constants_claims_to_cut`.
- 공백:
  - 같은 테마 안에서 행마다 `j` 가 다른 경우(종목 노트 블렌드)의 `review` 슬롯 예산 테스트가 없다(심층 리뷰 1). 기존 테스트는 테마 내 `j` 가 같은 합성 행을 쓴다.
  - `j = NaN` 입력 테스트가 없다(심층 리뷰 2).
