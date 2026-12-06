# src/msa/l1/scoreboard.py

지표 → 횡단면 백분위 → 블록 점수 → 블록 백분위 → **S2 집계**(풀 자격 `pool = mean(A_pct, B_pct) ≥ 0.5` 안에서
C·E·F 클래스 가중합) → 순위·플래그로 스코어보드를 만든다. 한 월말용(`build_scoreboard`, `msa scan`)과 전 월말
벡터판(`scoreboard_history`, 백테스트 입력)이 같은 집계 함수 `aggregate_scores` 를 쓴다. L1 의 마지막 계산 단계이며,
결과는 L3(상위 K 테마)·섹터 관문(`POOL_MIN`)·L4(`xs_pct`)로 흘러간다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `BLOCKS`·`POOL_BLOCKS`·`POOL_MIN`·`TIMING_BLOCKS` | 선언 상수 | — | — | `sector.py`(`POOL_MIN`), `l1/structures.py`, `l1/backtest.py`, `pipeline/daily.py`(`BLOCKS`), `tests/test_basis.py` |
| `ORIENTATION`·`SCORED` | 지표 방향·블록 구성 | — | 모듈 로드 시 `AssertionError`(불일치) | `l1/backtest.py`, 테스트 |
| `xs_pct(values, orientation)` | 횡단면 백분위(평균 순위) | `Series` | — | `l4/features.py`, `l4/axes.py`, `l4/backtest.py`, 내부 |
| `aggregate_scores(BP, W)` | S2 집계 | `(score, score_s0, pool, eligible, avail)` | — | 내부(`build_scoreboard`·`scoreboard_history`) |
| `Scoreboard` | `(date, table, indicator_pct, meta)`; `top_k(k=8)`, `render(top=None)` | — | — | `l1/scan.py`, `ops/reproduce.py`, `tests/test_ops_reproduce.py`; `top_k` 는 `tests/test_l1_pipeline.py` 만 |
| `build_scoreboard(ind, themes, date, *, n_live=None)` | 한 월말 | `Scoreboard` | `KeyError`(버킷 없음·모르는 클래스) | `l1/scan.py`(`run_scan`) |
| `render_flags(r)` | 행 → 플래그 문자열 | `str` | — | 내부 |
| `scoreboard_history(ind, themes)` | 전 월말 긴 표 | `DataFrame` | `KeyError` | `l1/backtest.py`, `l1/structures.py`, 테스트 |

비공개지만 외부가 쓰는 것: `_weights`·`_weighted_score`(`l1/structures.py`).

## 데이터 흐름

**입력**: `Indicators.monthly`(blocks 산출), `ThemeSet`(테마 → `cycle_class`, `min_constituents`, `etf_proxy`),
`msa.themes.BLOCK_WEIGHTS`(`docs/02` §7 표), 선택적으로 `n_live`(오늘의 생존 구성원 수). 파일·DB·네트워크 없음.

**변환**

1. 그 월말 행을 `Indicators.bucket_for(date)` 로 고른다(과거 asof 는 직전 완결 월말, 오늘은 부분 버킷).
2. `SCORED` 의 지표마다 `xs_pct`(방향이 −1 이면 부호를 뒤집고 평균 순위 백분위).
3. 블록 점수 = 지표 백분위의 평균(결측 제외). 블록 점수를 다시 `xs_pct`.
4. `aggregate_scores` — `score_s0`(6블록 재정규화 가산, 감사용), `pool`(A·B 평균, 하나만 있으면 그것),
   `eligible = pool ≥ 0.5`, `score`(C·E·F 재정규화 가중합, 자격 테마만).
5. 표 조립 — `small_sample`(`n_live < min_constituents`), `secular`, `breadth_lead`, 축 1 상태·판정·contested,
   `ebitda_nonpos_share`, `short_hist`, `no_etf_proxy`, `cpi_missing`, `flags`, 점수 내림차순 순위(자격 없으면 순위 NaN).
6. `scoreboard_history` 는 같은 계산을 `groupby(level="date").rank(pct=True)` 로 한 번에 하고, 블록 평균은
   `_row_mean_as_per_date` 로 월말별 pandas 합산 순서를 흉내 내 **비트 단위로** 같은 값을 만든다.

**출력**: `Scoreboard.table`(index theme; `rank, cycle_class, score, score_s0, pool, eligible, A..F, A_pct..F_pct,
*_n_ind, blocks_missing, n_live, small_sample, …, flags`), `indicator_pct`, 또는 (date, theme) 긴 표.

**PIT**: 이 모듈은 입력 지표의 PIT 성질을 그대로 물려받는다. 횡단면 연산은 한 월말 안에서만 일어나므로 시점 간
누설이 없다. 단 `n_live` 는 호출자가 주는 **오늘의** 구성원 상태다(`scan.py` 리뷰 참조).

## 불변식·규칙

- **§1**: `ORIENTATION`·`SCORED`·`POOL_MIN = 0.5`·`POOL_BLOCKS`·`TIMING_BLOCKS`·`BLOCK_WEIGHTS` 는 선언값이다. `POOL_MIN`
  은 `msa.basis` 레지스트리에 `NoBasis`("중앙값 이상이라는 무정보 컷")로 등록돼 있고, `structures.S2_POOL_MIN` 과 `sector`
  가 같은 객체를 import 한다(`tests/test_basis.py`·`tests/test_sector_gates.py` 가 `is` 로 검사). S2 구조는
  `docs/12` 사전 등록 → M3.6 → 2026-08-23 채택 경로로 들어왔다.
- `docs/02` §7.2 가 기록한 사실을 같이 적는다: S2 에서 48개 가중치 중 A·B·D 열 24개는 순위에 쓰이지 않고(`score_s0` 에만
  산다), 재정규화 후 `discretionary_demand` 와 `secular_growth` 는 순위 함수가 같다. 문서는 이것을 고치지 않기로 했다.
- **§2**: 자격 미달은 버리지 않고 `풀 미달(관찰)` 플래그와 함께 표에 남긴다. 블록 결측은 `blocks_missing` 으로 적는다.
  소표본은 점수를 건드리지 않고 플래그만 단다.

## 심층 리뷰

1. **위험 · VERIFIED(코드), 운영 영향 없음** — `Scoreboard.top_k`: `t.sort_values(["_penal", "score"], ascending=[True, False])`
   는 `score` 가 NaN 인 행을 각 `_penal` 그룹 끝에 둔다. 그래서 순서가 "비소표본·자격 → **비소표본·자격 미달(NaN)** →
   소표본·자격 → 소표본·미달" 이 된다. 비소표본 자격 테마가 k 개보다 적으면 `head(k)` 가 순위 없는 관찰 목록 테마를 상위 K
   로 돌려준다. 운영 호출자는 없고(`tests/test_l1_pipeline.py` 만) L3 는 디스크의 `scoreboard.csv` 를 읽으므로 지금 결과에는
   영향이 없다. `score.notna()` 로 먼저 거르면 이름과 동작이 맞는다.
2. **위험 · SUSPECTED** — `_row_mean_as_per_date` 는 "pandas 가 NaN 이 있으면 C-순서 사본을 만들어 쌍별 합산을 쓴다" 는
   **pandas·numpy 내부 동작**을 재현해 `build_scoreboard` 와 비트 단위 일치를 맞춘다. pandas/numpy 업그레이드로 합산 경로가
   바뀌면 1 ulp 차이가 동률을 깨 순위가 바뀔 수 있다고 docstring 스스로 적는다.
   `tests/test_l1_pipeline.py::test_scoreboard_history_exact_with_ties_and_nans` 가 지키지만, 업그레이드 때 그 테스트가 깨지면
   "어느 쪽이 정본인가" 를 정해야 한다. 블록 평균을 고정 순서 합(예: `np.add.reduce` 순차)으로 두 경로 모두 바꾸면 내부 동작
   의존이 사라진다.
3. **개선 · VERIFIED** — `blocks_missing` 은 `aggregate_scores` 의 `avail`(= `score_s0` 계산의 6블록 결측)에서 만든다.
   S2 순위에 쓰이지 않는 A·B·D 결측도 `blocks_missing=D` 처럼 같은 플래그로 찍혀, 순위 점수가 재정규화됐다는 뜻으로 읽힌다.
   D 는 어느 점수에도 안 들어간다(`docs/02` §7.1). 순위용 결측(C·E·F)과 표시용 결측을 나눠 적으면 오독이 줄어든다.
4. **개선 · VERIFIED** — `SCORED`·`ORIENTATION` 정합성을 모듈 최상위 `assert _i in ORIENTATION` 로 검사한다. `python -O` 에서는
   사라진다. 테스트로 옮기거나 `if …: raise` 로 바꾸면 최적화 모드에서도 남는다.
5. **좋은 점 · VERIFIED** — `aggregate_scores` 하나를 단일 월말 경로와 전 월말 경로가 공유하고,
   `tests/test_l1_structures.py` 가 `structures` 의 S2 를 `scoreboard_history()["score"]` 와 `assert_series_equal` 로 맞춘다.
   검정한 규칙과 운영 규칙이 갈라질 길이 막혀 있다.
6. **좋은 점 · VERIFIED** — 자격 미달 테마도 표에서 지우지 않고 `rank = NaN`·`풀 미달(관찰)` 로 남긴다 — "버린 것이 아니라
   관찰 목록" 이라는 `docs/02` §8 의 서술 그대로다.

## 테스트

- `tests/test_l1_pipeline.py`: `test_pipeline_shapes_flags_and_weights`(`score_s0`·S2 식 대조, `top_k` 1건),
  `test_missing_block_renormalizes_weights`, `test_scoreboard_history_matches_per_month_loop`,
  `test_scoreboard_history_exact_with_ties_and_nans`, `test_axis1_counts_come_from_the_scoreboard_only`.
- `tests/test_l1_structures.py`(S2 동일성), `tests/test_basis.py`·`tests/test_sector_gates.py`(`POOL_MIN` 동일 객체),
  `tests/test_ops_reproduce.py`(`Scoreboard.render` 재현).
- 공백: `top_k` 가 자격 미달을 섞는 경우, `render_flags` 의 개별 분기(축 1 상태·contested·`no_etf_proxy`), `n_live` 가 없는 경우의
  `small_sample=False` 기본값이 테스트되지 않는다.
