# src/msa/l1/structures.py

사전 등록된 집계 **구조** 검정 두 개를 같은 백테스트 기계로 돌린다: M3.6(`docs/12` §4 — A 를 가산 항이 아니라
조건으로: 후보 S1·S2, 기준 S0)과 M3.7(`docs/17` — 같은 자격 안에서 순위만 바꾸기: S3 = `C_pct`, S2ʹ(`S2p`) = C·E,
기준 S2). 새 통계 함수는 없고 `backtest.py` 의 IC·스프레드·부트스트랩·DSR·PBO 를 그대로 쓴다.
CLI `msa backtest l1-structures` 의 본체이며 산출물은 `state/backtests/l1/<store_end>/structures_*` 다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| 선언 상수 `S1_DD_MAX`·`S1_MONTHS_MIN`·`S2_POOL_MIN`(= `POOL_MIN` 객체)·`S1_BLOCKS`·`S2_POOL_BLOCKS`·`S2_TIMING_BLOCKS`·`S3_BLOCK`·`S2P_TIMING_BLOCKS` | — | — | — | 테스트(`test_l1_structures.py`, `test_basis.py`) |
| `STRUCTURES`·`CANDIDATES`·`CANDIDATES_M37`·`DIFF_BASE`·`DIFF_PAIRS`·`PBO_VARIANTS`·`N_TRIALS_ADDED`(24)·`N_TRIALS_ADDED_M37`(36) | — | — | — | 내부, 테스트 |
| `structure_scores(ind, themes, scores=None)` | 5구조 점수·자격 | `DataFrame` | `KeyError` | 내부, `tests/test_l1_structures.py` |
| `StructureResult` | 결과 묶음 dataclass | — | — | 내부, `cli.py`(간접) |
| `spread_diff_series(sp)` | `X − S2` 짝지은 월별 차(긴 표) | `DataFrame` | `KeyError`(변형 열 없음) | 내부, `tests/test_l1_structures.py` |
| `run_structure_backtest(panel, ind, themes, *, scores, fwd, n_trials_base)` | 전체 검정 | `StructureResult` | `ValueError`(IC 쌍 없음) | 내부(`run_structures`) |
| `render_structure_report(res)` | 사람용 보고서 | `str` | — | `cli.py` |
| `run_structures(*, out_root=None, write=True, force=False)` | 캐시 → 검정 → 저장 | `StructureResult` | `StoreError` 등 | `cli.py`(`backtest l1-structures`). `l4/structures.py` 의 같은 이름 함수는 별개다 |

## 데이터 흐름

**입력**: `backtest.load_inputs()` → `scan.prepare_inputs(allow_fetch=False, coverage_gate=False)` 의 패널·지표·테마
(`state/cache/` 지문 캐시, `MSA_DUCKDB` 스토어는 `require_backtest_store()` 확인). 네트워크 없음.

**변환**

1. `structure_scores` — `scoreboard_history` 의 블록 백분위·클래스를 그대로 가져와:
   - S0 = `score_s0`(구 복합).
   - S1 = 자격 `dd_10y ≤ −0.50 AND months_since_peak ≥ 12`, 점수 B..F 재정규화 가중합.
   - S2 = 자격 `mean(A_pct, B_pct) ≥ POOL_MIN`, 점수 C·E·F 재정규화.
   - S3 = 같은 자격, `C_pct`. S2p = 같은 자격, C·E 재정규화.
   - 백분위는 **전 우주 횡단면**(자격 집합 안에서 다시 매기지 않음 — 머리말에 선언).
2. `forward_excess`(1·3·6·12M), `small_sample_history`, `rank_ic_series`, `spread_series`, 요약.
3. `spread_diff_series` — 스프레드 긴 표를 (date, horizon) × variant 로 펴서 `S3−S2`, `S2p−S2` 를 만들고 같은 긴 표
   형식으로 `summarize_spread` 에 넣는다.
4. DSR — 시도 수 `count_trials()["total"]`(608) + 24 + 36 = **668** 로 IC·스프레드·스프레드 차 각각.
5. 판정 — M3.6: 주 창·12M IC CI 하한 > 0 → pass. M3.7: 주 창·12M 스프레드 차 CI 로 `beats_S2`/`indistinguishable`/
   `worse_than_S2`(`_diff_verdict`). PBO(전략 = S2·S3·S2p)는 싣되 판정에 넣지 않는다.
6. `run_structures` 가 CSV·JSON·보고서를 `write_snapshot` 으로 쓴다.

**출력**: `structures_report.txt`, `structures_{ic,spread,spread_diff}_summary.csv`, `structures_spread_diff_timeseries.csv`,
`structures_eligibility.csv`, `structures_ic_timeseries.csv`, `structures_verdict.json`, `structures_verdict_m37.json`,
`structures_dsr.json`, `structures_meta.json`.

**PIT**: 백테스트 경로다. 점수의 PIT 는 `blocks.py`·`fundamentals.py` 에서, 전진 수익률의 PIT 는 `backtest.forward_excess`
(t 이후 가격만, 미완결 끝점·비활성 구간 제외)에서 온다. 이 모듈은 새 데이터 접근이 없다. `blocks.py` 리뷰 심층 1 의
실물 참조 look-ahead 는 F 블록을 통해 S2·S2p 에 들어간다(S3 는 C 만 쓰므로 무관).

## 불변식·규칙

- **§1**: 후보·임계·1차 지표·합격 기준이 `docs/12` §4·`docs/17` §2~§4 에 실행 전에 고정됐고, 코드는 그 선언을 상수로 옮겼다.
  `S2_POOL_MIN = POOL_MIN` 으로 같은 값을 두 곳에 두지 않는다(2026-08-28). 보고서 마지막 줄이 "이 표로 가중치·임계·후보를
  옮기지 않는다" 를 박아 둔다.
- 시도 수 정산: `docs/17` §6 의 `668 = 608 + 24 + 24 + 12` 와 코드 `count_trials()["total"] + N_TRIALS_ADDED +
  N_TRIALS_ADDED_M37`(= 608 + 24 + 36)이 일치한다.
- **§7**: 산출은 IC·스프레드 CI·DSR·PBO 다. 보고서가 스프레드를 `%p` 로 찍지만 `docs/17` §7 이 "스프레드는 포트폴리오
  수익률이 아니다" 를 해석 경계로 둔다.
- **§2**: S1 자격 우주가 20 미만인 달 수(`S1_months_lt_20`)와 `n_months_dropped` 를 싣는다.

## 심층 리뷰

1. **개선 · VERIFIED** — `S2_POOL_BLOCKS: tuple[str, ...] = ("A", "B")`·`S2_TIMING_BLOCKS = ("C", "E", "F")` 는
   `scoreboard.POOL_BLOCKS`·`TIMING_BLOCKS` 와 **값만 같은 별도 선언**이다. 2026-08-28 에 `POOL_MIN` 을 같은 객체로 묶은
   이유("한쪽만 바꾸면 검정이 실제로 안 쓰는 규칙을 잰다")가 블록 튜플에도 그대로 적용된다. 실제 방어선은
   `tests/test_l1_structures.py` 의 `assert_series_equal(sc["S2"], sb["score"])`(행동 동일성)라 드리프트는 테스트로는 잡히지만,
   선언 차원에서는 `S2_POOL_BLOCKS = POOL_BLOCKS` 처럼 import 하는 편이 같은 규약과 맞는다.
2. **위험 · VERIFIED** — `run_structure_backtest` 의 `n_total = base + N_TRIALS_ADDED + N_TRIALS_ADDED_M37` 은 668 이지만,
   같은 저장소의 `msa backtest l1`(`backtest.run_backtest_frames`)은 여전히 `count_trials()` = 608 로 DSR 을 낸다. `docs/17` §6 은
   "DSR 은 668 로 정산한다 … 분모가 늘었으므로 M3.6 의 DSR 은 낮아진다. 그것이 맞다" 고 적었다. 두 명령이 같은 칸(주 창·12M
   `score`)에 다른 시도 수를 쓰므로 `backtest l1` 의 DSR 이 낙관 쪽으로 남는다(`backtest.py` 리뷰 심층 2).
3. **위험 · VERIFIED(잠재)** — `spread_diff_series`: `wide[a] - wide[b]` 는 `pivot_table` 결과에 변형 열이 있어야 한다.
   어떤 변형이 모든 달에 NaN 이면 `pivot_table` 이 그 **열**을 버려 `KeyError` 가 난다(행이 버려지는 경우는 주석대로 처리했지만
   열이 버려지는 경우는 처리하지 않았다). 실제 데이터에서는 S3·S2p·S2 가 같은 자격이라 함께 비거나 함께 차므로 발생 가능성은 낮다.
4. **개선 · VERIFIED** — `verdicts[v]["spread_12m"]["mean"]` 등은 판정에 쓰이지 않는 부차 눈금인데, M3.6 판정 dict 안에
   pass/fail 과 같은 층위로 실린다. `docs/17` §3.2 가 "하나라도 판정에 끌어들이면 1차 지표가 여섯 개가 된다" 고 경계한 것과
   같은 이유로, `secondary` 하위 키로 분리하면 소비자가 혼동할 여지가 줄어든다.
5. **좋은 점 · VERIFIED** — `spread_diff_series` 가 `pivot_table` 이 전부 NaN 인 행을 버리는 함정을 알고 `uni`·`sml` 을
   `wide.index` 로 `reindex` 한다. 주석이 "길이가 우연히 맞으면 조용히 다른 달의 n 이 붙는다" 고 실패 방식을 적고, 테스트
   `test_spread_diff_series_survives_a_month_where_every_variant_is_nan` 이 지킨다.
6. **좋은 점 · VERIFIED** — `_diff_verdict` 가 `docs/17` §4 의 한쪽 판정(하한 > 0 만 "이겼다")을 그대로 옮기고 NaN 이면
   `undetermined` 로 둔다. "거의 넘었다" 로 읽을 여지가 코드에 없다.

## 테스트

- `tests/test_l1_structures.py`: 선언 상수(`docs/12`·`docs/17` 대조), S1 자격·재정규화, S2 자격·`sb["score"]` 동일성,
  S3·S2p 동일 자격, `spread_diff_series` 짝·요약 기계 공유, 전부 NaN 인 달 생존, `_diff_verdict` 한쪽 판정.
- `tests/test_basis.py`: `S2_POOL_MIN is POOL_MIN`.
- 공백: `run_structure_backtest`·`render_structure_report`·`run_structures` 전체를 합성 패널로 도는 테스트가 없다
  (`tests/test_pipeline_run.py` 가 패치하는 `run_structures` 는 `msa.l4.structures` 의 것이다). 668 시도 수가 DSR 호출에 실제로 들어가는지, 변형 열이 통째로 빠질 때의 동작도
  테스트가 없다.
