# src/msa/l4/barbell.py

`axes.score()` 출력에서 앵커/토크 바벨 2~4 종목을 고르는 순수 함수다. 2026-08-24 이후 **관찰용**이다. 고른 결과는 `ranking.csv` 의 `barbell_obs` 열과 `meta.json` 의 `barbell_observation` 블록에만 실리고 선정에는 쓰이지 않는다.
파이프라인에서는 L4 의 관찰 계층이다. 오늘의 경로에서는 `picks.rank_theme` 이, 백테스트 경로에서는 `structures.select_b0`(`docs/15` 의 B0 후보)가 부른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `Barbell` | frozen dataclass(`anchors: list[str]`, `torques: list[str]`), 속성 `n`, `anchor_share`(n=0 이면 NaN), 메서드 `label(ticker)` → `"ANCHOR"`/`"TORQUE"`/`""` | — | — | `picks.py`, `structures.py`, 테스트 |
| `classify` | `(scored, top=DEFAULT_TOP)` | `Barbell` | `ValueError`(`top < 1`), `KeyError`(`s_pct`·`t_pct` 열 없음) | `picks.rank_theme`, `structures.select_b0`, `tests/test_l4_axes.py`, `tests/test_l4_structures.py` |
| 상수 | `ANCHOR_S_MIN = 0.5`, `TORQUE_S_EXCLUDE_LE = 0.25`, `DEFAULT_TOP = 4` | — | — | `picks.py`(`DEFAULT_TOP`), `structures.py`(meta), 테스트 |

## 데이터 흐름

- 입력: index ticker 의 표 하나. 필요한 열은 `s_pct`, `t_pct`, 선택적으로 `marginal_producer`. 스토어·파일·환경변수를 읽지 않는다. PIT 문제는 상류에서 끝난다. 백테스트 경로(`structures`)는 캐시 패널의 `tp_marginal_producer`(0/1)를 `x > 0.5` 로 불리언에 되돌려 넘긴다.
- 변환:
  1. `marginal_producer` 를 nullable boolean 으로 읽고 `NA → False`(한계생산자 아님)로 둔다.
  2. 전체를 `t_pct ↓ → s_pct ↓ → ticker ↑` 로 정렬한다(`t_pct` NaN 은 맨 뒤, `kind="mergesort"`).
  3. `n_anchor = max(1, top // 2)`. 앵커 풀은 `s_pct ≥ 0.5` 이고 한계생산자가 아닌 것. 정렬 순서대로 앞에서 `n_anchor` 개.
  4. 토크 풀은 `s_pct > 0.25` 이고 `t_pct` 가 있으며 앵커가 아닌 것. 앞에서 `top − len(anchors)` 개.
- 출력: `Barbell(anchors, torques)`. 앵커가 모자라면 그 자리를 토크가 채우고, 토크 후보가 모자라면 자리가 빈다.

## 불변식·규칙

- **§1**: `ANCHOR_S_MIN`·`TORQUE_S_EXCLUDE_LE`·`n_anchor` 배분식·`DEFAULT_TOP` 은 2026-08-24 개정에서 하나도 옮기지 않았다(`docs/15` §5.1). 값이 그대로여야 "옛 규칙이라면 무엇을 골랐을까" 를 관찰할 수 있다는 것이 모듈 docstring 의 논거다.
- **§4**: 결정론이다. 정렬은 안정 정렬이고 ticker 가 마지막 타이브레이커다.
- **§2**: 자리가 비는 것을 숨기지 않는다. `anchor_share` 와 `n` 이 비율을 드러내고, `structures` 가 미달 사유(`b0_no_anchor_candidate`·`b0_torque_pool_short`)를 센다.

## 심층 리뷰

1. **개선 · VERIFIED — `s_pct` 가 NaN 인 종목은 앵커와 토크 어느 쪽에도 들어갈 수 없는데, 그 사실이 세어지지 않는다.**
   `(t_order["s_pct"] >= ANCHOR_S_MIN)` 과 `(t_order["s_pct"] > TORQUE_S_EXCLUDE_LE)` 는 NaN 에서 둘 다 `False` 다. 모듈 docstring 은 "토크의 S̃ 하위 25% = `s_pct ≤ 0.25` 제외" 만 선언했고 NaN 처리는 적지 않았다. 2026-08-26 이후 E4·E5·E6(생존 미판정) 종목이 적격으로 남으므로 `s_raw` 가 NaN 인 종목이 이전보다 많다. 관찰 라벨이라 선정에는 영향이 없지만, `structures` 의 B0 미달 사유에도 이 경로가 따로 잡히지 않는다.
2. **개선 · VERIFIED — `marginal_producer` 의 NA 를 "아니다" 로 읽는다.**
   `not_marginal = ~(mp.fillna(False).astype(bool))` 은 사분위가 정의되지 않은 테마(구성원 4개 미만)의 종목 전부를 앵커 후보로 둔다. docstring 의 "`marginal_producer` 가 True 가 아닐 것" 과 문자 그대로는 일치한다. 판정 불가를 통과로 두는 방향이라 이 저장소의 다른 곳(E6 등)과 태도가 다르다는 점만 적는다. 관찰용이므로 바꿀 이유는 약하다.
3. **좋은 점 · VERIFIED** — 앵커는 `t_pct` NaN 을 배제하지 않고 뒤로 보내고, 토크는 `t_pct.notna()` 를 요구한다. "T̃ NaN 은 T̃ 상위일 수 없다" 는 문서 서술을 그대로 구현했다.
4. **좋은 점 · VERIFIED** — `classify` 가 입력을 변경하지 않는다(`assign` 으로 사본에 `_tk` 를 붙인다). `structures.select_b0` 가 이 함수를 그대로 불러 B0 의 정본이 하나로 유지된다.

0 나눗셈은 `anchor_share` 의 `if self.n else math.nan` 으로 막혀 있다. PIT 와 관련된 접근은 없다.

## 테스트

- `tests/test_l4_axes.py`: `test_barbell_anchor_from_top_s_highest_t_and_torque_excludes_bottom_s`, `test_barbell_fills_from_torque_when_no_anchor_candidates`, `test_barbell_torque_requires_computable_t`, `test_barbell_top_1_and_empty`, `test_selection_group_is_uniform_and_barbell_is_observation_only`.
- `tests/test_l4_structures.py`: `test_b0_is_barbell_classify_top_k`, `test_b0_anchor_and_torque_thresholds`, `test_b0_records_shortfall_when_no_anchor_candidate`.
- 공백: `s_pct` NaN 종목의 처리, `marginal_producer` 열이 없는 입력(`pd.NA` 기본값 경로)의 테스트가 없다.
