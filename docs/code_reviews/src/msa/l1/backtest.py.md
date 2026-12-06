# src/msa/l1/backtest.py

L1 스코어보드의 **관문 0**(`docs/10` §2, 로드맵 M3.5) — 월말 스코어와 3·6·12개월 전진 SPY 초과수익 사이의 횡단면
rank-IC, 상위 8 − 하위 8 스프레드, 블록 부트스트랩 CI, 시도 수를 명시한 DSR, CSCV PBO, 브레드스 선행성을 잰다.
전략 수익률은 만들지 않는다(`CLAUDE.md` §7). CLI `msa backtest l1` 의 본체이고, 통계 기계는 `structures.py`(M3.6·M3.7)와
L4 백테스트(`l4/backtest.py`·`l4/structures.py`)가 그대로 가져다 쓴다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| 상수 `HORIZONS`·`PBO_HORIZON`·`GATE_HORIZON`·`PRIMARY_START`·`MIN_THEMES_XS`·`MIN_THEMES_CLASS`·`TOP_K`·`BOOT_*`·`PBO_*`·`DSR_THRESHOLD`·`PBO_THRESHOLD`·`VARIANTS`·`WINDOWS`·`PARTITION_ALL` | 선언 | — | — | `l1/structures.py`, `l4/backtest.py`, `l4/structures.py`, 테스트 |
| `count_trials(n_indicators=29)` | 시도 수 규칙 | `dict`(total=608) | — | `l1/structures.py`, `tests/test_l1_backtest.py` (L4 는 `l4/structures.py` 에 자기 `count_trials` 를 따로 둔다) |
| `Forward` | `(excess: {h: date×theme}, last_complete, exclusions)` | — | — | `l1/structures.py` |
| `forward_excess(panel, horizons)` | 전진 초과수익 | `Forward` | `ValueError`(완결 월 없음) | `l1/structures.py`, 테스트 |
| `small_sample_history(panel, themes)` | 월말 `n_listed < min_constituents` | `DataFrame[bool]` | — | `l1/structures.py`, 테스트 |
| `spearman(x, y)` | 짝 맞춘 Spearman | `(ρ, n)` | — | 테스트 |
| `rank_ic_series(scores, fwd, classes, *, variants, horizons, min_n, min_n_class)` | 월별 IC 긴 표 | `DataFrame` | `ValueError`(쌍 없음) | `l1/structures.py`, 테스트 |
| `indicator_ic_series(ind, fwd, …)` | 지표 단독 IC | `DataFrame` | — | 내부, 테스트 |
| `spread_series(scores, fwd, small, *, variants, k=8, min_n=20)` | 상위 K − 하위 K | `DataFrame` | — | `l1/structures.py`, 테스트 |
| `ar1`·`effective_n`·`block_bootstrap_mean`·`mean_pairwise_corr`·`avg_cross_corr` | 유효 표본·CI | 수치/`dict` | — | 내부(`_summarize_series`), `l4/backtest.py`(`mean_pairwise_corr` 직접, 나머지는 `_summarize` 경유), `l4/structures.py`(`_summarize` 경유), 테스트 |
| `summarize_ic`·`summarize_indicator_ic`·`summarize_spread` | window×키 요약 | `DataFrame` | — | `l1/structures.py`, 테스트 |
| `breadth_lead_episodes`·`breadth_cross_precision`·`summarize_breadth_lead` | 브레드스 선행성 | `DataFrame`/`dict` | — | 내부, 테스트 |
| `dsr_of_series(x, n_trials, *, horizon)` | 중첩·비중첩 DSR | `dict` | — | `l1/structures.py`, `l4/backtest.py`, `l4/structures.py` |
| `pbo_of_spreads(sp, *, window, horizon, max_splits, variants)` | CSCV PBO | `dict` | — | `l1/structures.py`, `l4/backtest.py` |
| `overfitting_summary(ic, sp, trials, *, pbo_max_splits)` | DSR·PBO 묶음 | `dict` | — | 내부, 테스트 |
| `verdict(ic_summary, overfit)` | 관문 판정 | `dict` | — | 내부, 테스트 |
| `BacktestResult`·`run_backtest_frames(panel, ind, themes, *, scores, with_indicator_ic, pbo_max_splits)` | 전체(스토어 불필요) | `BacktestResult` | — | 테스트 |
| `load_inputs(*, force, compute_vcp)` | `scan.prepare_inputs` 위임 | `(panel, ind, themes, info)` | `StoreError` | `l1/structures.py`(`run_structures`) |
| `run_backtest(*, out_root, write, force)`·`write_outputs(res, out_dir)`·`render_report(res)` | 실행·저장·보고 | — | — | `cli.py`(`backtest l1`), 테스트 |

L4 는 비공개 헬퍼 `_spearman_rows`·`_summarize`·`_plain`·`_window_slice` 도 import 한다(`l4/backtest.py`, `l4/structures.py`).

## 데이터 흐름

**입력**: `load_inputs` → `require_backtest_store()` 확인 후 `scan.prepare_inputs(allow_fetch=False, coverage_gate=False)`
— 지문 캐시(`state/cache/l1_*`)의 패널·재무·지표, FRED 는 캐시만(받지 않음), 미분류 시총 관문 생략. 환경 변수는
`MSA_STATE`·`MSA_DUCKDB`.

**변환**

1. `scoreboard_history` → 변형 `("score", "A".."F")`. **2026-08-23 S2 채택 이후 `score` 는 S2**(자격 테마만, 나머지 NaN)다.
2. `forward_excess` — 월말 EW 지수(`resample("ME").last()`)로 `P[t+h]/P[t] − 1 − (S[t+h]/S[t] − 1)`. 끝점이 완결 월이 아니거나
   `(t, t+h]` 중 활성(`n_ret ≥ 1`)이 아닌 달이 있으면 NaN 으로 두고 건수를 `exclusions` 에 센다.
3. `rank_ic_series` — 월말 × 테마 행렬에서 유효 수가 같은 행끼리 묶어 Spearman(행별 루프와 비트 동일). 전체·`cycle_class`
   8 파티션, 문턱(20·5) 미만은 `ic=NaN` 행으로 남겨 센다.
4. `spread_series` — 소표본(월말 `n_listed < min_constituents`, 모르면 소표본 취급)을 양끝에서 빼고 상위 8 − 하위 8.
5. `_summarize` — 창(주 창 2011-01–, 전 구간)별 평균·AR1·N_eff·12개월 이동블록 부트스트랩 2000회(시드 0) CI.
6. `overfitting_summary` — `count_trials()`(608) 로 DSR(중첩·h 간격 비중첩), 1·3·6·12M 스프레드 PBO(S=16, 12,870 조합).
7. `verdict` — 주 창·12M·`score` IC 의 CI 하한 > 0 이면 pass.
8. `write_outputs` — `state/backtests/l1/<store_end>/` 에 CSV 8종·JSON 4종·`report.txt`.

**PIT**: 백테스트 경로다. 전진 수익률은 t 이후 가격만 쓰고(테스트 `test_forward_excess_perturbing_past_does_not_change_forward`),
부분 월을 끝점으로 쓰지 않는다. 스코어 쪽 PIT 는 입력 지표에 달려 있다 — 가격·재무는 PIT, **실물 참조(F 블록 `unit_cagr_5y`)는
발표 시차·정정치 look-ahead 가 있다**(`blocks.py` 리뷰 심층 1). `load_inputs` 가 FRED 캐시를 그대로 읽으므로 캐시가 있는
지금은 다음 실행부터 영향을 받는다.

## 불변식·규칙

- **§1**: 머리말이 "이 모듈은 튜닝 루프가 아니다" 를 선언하고, 모든 상수(호라이즌·창·K·부트스트랩·PBO 블록)에 근거를 단다.
  판정 규칙은 결과를 보기 전에 `verdict` 에 고정됐다. 보고서 끝에 "이 수치로 가중치를 옮기지 않는다" 를 찍는다.
- **§2**: 전진 수익률 제외(미완결 끝점·비활성 구간·전진 없는 월말), 문턱 미만 달(`n_months_dropped`), 소표본 제외 수를 전부
  센다(`exclusions.json`).
- **§7**: 산출은 IC·스프레드·CI·DSR·PBO 다. CAGR·Sharpe·승률을 만들지 않는다. 시도 수를 숫자로 명시한다(`count_trials`).

## 심층 리뷰

1. **위험 · VERIFIED** — S2 채택 뒤 `VARIANTS = ("score", *BLOCKS)` 의 `score` 는 S2(자격 ~65 테마 안의 C·E·F)인데 코드의 문구는
   전부 구 복합을 가리킨다: `verdict` 의 `"rule": "… 복합 score 의 rank-IC …"`, `render_report` 의 `"복합 IC 평균"`,
   `"PBO(주 창·12M·S=16, 전략=복합+블록 6)"`, 머리말 "통과 판정 — … 복합 IC". `docs/backtest-l1.md` §13 은 "앞으로 `score` 변형은
   S2 를 잰다" 고 적었지만 `msa backtest l1` 의 산출물은 여전히 "복합" 이라고 말한다. 게다가 PBO 의 "전략" 집합이 이제 서로 다른
   우주(S2 는 자격 집합, 블록 단독은 전 우주)를 섞으므로 M3.5 의 PBO 와 같은 물건이 아니다. 문구·메타에 "score = S2(2026-08-23~)"
   를 명시해야 다음 실행 결과가 §0 의 수치와 비교되지 않는다.
2. **위험 · VERIFIED** — `run_backtest_frames` 는 `trials = count_trials(...)`(608)로 DSR 을 정산한다. 그런데 저장소 전체의 시도
   계정은 `docs/12` §4.2(+24)와 `docs/17` §6(+36)을 거쳐 **668** 이고, `structures.run_structure_backtest` 는 668 을 쓴다. 같은 칸
   (주 창·12M·`score`=S2)을 두 명령이 다른 N 으로 정산하므로 `msa backtest l1` 의 DSR 이 낙관 쪽이다. `docs/17` §6 의 "668 은
   하한이다" 와도 어긋난다. 저장소 전역 시도 수를 한 곳(예: `count_trials` 의 확장)에서 읽게 하면 갈라지지 않는다.
3. **위험 · SUSPECTED** — `_boot_index` 는 `functools.cache`(무한)로 `(n, block, n_boot, seed)` 별 `n_boot × n` int64 배열을 들고 있다.
   n ≈ 345 이면 배열 하나가 약 5.5 MB 이고, IC·스프레드·지표·L4 요약이 서로 다른 n 을 수십 개 만들면 프로세스 수명 동안 수백 MB 를
   잡는다. 결과 정확성 문제는 아니고 메모리 문제이며, `lru_cache(maxsize=…)` 로 상한을 두면 같은 난수열 보장은 유지된다.
4. **개선 · VERIFIED** — L4 가 `_spearman_rows`·`_summarize`·`_plain`·`_window_slice` 같은 **비공개** 이름을 import 한다. 이 파일의
   리팩터(예: `_summarize` 열 순서 규약)가 L4 백테스트의 산출 형식을 조용히 바꿀 수 있다. 공용 통계 모듈로 옮기거나 공개 이름으로
   승격하는 편이 계층 경계(`docs/08` "계층 간 결합은 파일 스키마로") 와 맞는다.
5. **좋은 점 · VERIFIED** — `forward_excess` 가 미완결 끝점과 비활성 구간을 NaN 으로 두고 **센다**(`dropped_incomplete_endpoint`·
   `dropped_inactive_window`·`months_without_any_forward`). "3M 이라 적어 놓고 2.5M 을 재는 것은 조용한 절단" 이라는 머리말 규약을
   코드가 그대로 따른다.
6. **좋은 점 · VERIFIED** — `count_trials` 가 시도 수 식(`windows × [variants × horizons × (2 + classes) + variants + indicators × horizons]`)
   을 코드로 갖고 있어 `docs/backtest-l1.md` §7 의 608 과 테스트(`test_count_trials_rule_is_explicit`)가 같은 출처를 본다.
   `rank_ic_series` 는 문턱 미만 달을 지우지 않고 `ic=NaN` 행으로 남겨 빠진 달 수를 요약에서 셀 수 있게 한다.

## 테스트

- `tests/test_l1_backtest.py`: `forward_excess` 4종(미래 가격만·과거 교란 불변·부분 월·비활성), Spearman·`rank_ic_series`·
  `indicator_ic_series` 의 스칼라 루프 대조, 스프레드·소표본, `small_sample_history`, 부트스트랩 3종, AR1·N_eff, `count_trials`,
  DSR(선언 vs 다수 시도), PBO 4종(잡음·신호·벡터화 대조·짧은 표본), 브레드스 에피소드 3종, `run_backtest_frames`+`write_outputs`,
  `verdict` 2종, 실제 캐시 스모크·대조(`@pytest.mark.data` 2건).
- `tests/test_l4_backtest.py`·`tests/test_l4_structures.py` 가 공용 통계 헬퍼를 간접 검증한다.
- 공백: S2 채택 후 `score` 의 의미(자격 우주) 를 단언하는 테스트가 없다. 시도 수 608 과 668 의 정합, `_boot_index` 캐시 크기,
  `avg_cross_corr` 는 테스트가 없다.
