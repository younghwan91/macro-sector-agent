# src/msa/l5/run.py

L5 조립 모듈이다 — 입력 로드 → C6·게이트 필터와 확신도 압축 → `L_i` → 공분산 → SOCP → (테마 지수 사상 경로면) 테마 내 동일가중 되돌림 → ENB → 사다리·스탑·TP → `state/portfolio/<asof>/` 산출(`weights.csv`·`plan.md`·`diagnostics.json`, 선택 `positions-proposal.*`).
`msa portfolio`(`cli.py`)와 월간 케이던스(`pipeline/run.py`, `emit_positions=True`)가 `run_portfolio` 를 부른다. 순수 조립 함수 `build_portfolio` 는 파일을 쓰지 않아 테스트의 주 진입점이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `ThemeRow` | frozen — theme·c·c̃·출처·축1·편입·사유·비중·`ScenarioLoss` | — | — | `plan` |
| `PortfolioResult` | frozen + `diagnostics()` | `dict` | — | `plan`, `positions`, `pipeline/run.py`, `cli.py` |
| `equalize_uninformed_themes` | `(weights, picks, idio_vol_ann, warnings, bounds=None)` | `dict[ticker, w]` | — | `build_portfolio`, 테스트 |
| `build_portfolio` | `(inputs, *, asof, themes, daily_ew, stock_returns=None, inputs_dir="")` | `PortfolioResult` | `ValueError`(모르는 테마·공분산 원천 없음), `RiskInputError`, `OptimizeError` | `run_portfolio`, 테스트 |
| `write_outputs` | `(res, out_dir)` | `PortfolioResult`(`out_dir` 채움) | I/O | `run_portfolio`, 테스트 |
| `run_portfolio` | `(*, asof, inputs_dir, cases_path=None, capital_usd=None, cluster_caps=None, write=True, cache_dir=None, themes_path=None, state_dir=None, emit_positions=False)` | `PortfolioResult` | 위 전부 + `InputError`·`ProposalError`·`ValueError`(emit+no-write) | `cli.portfolio`, `pipeline/run.py`(1209행) |
| `cluster_caps_from_args` | `(raw: ["name=cap", …])` | `dict` | `ValueError` | `cli.portfolio` |

## 데이터 흐름

**입력**
- `<inputs>/picks.csv`·`<inputs>/theses/`(`inputs.load_inputs`), 케이스 표(기본 `paths().cases`), `state/themes.yaml`(`load_themes`).
- L1 패널 캐시 `state/cache/l1_panel_*.parquet` 의 테마 EW 일별 수익률(`risk.load_theme_ew_returns`) — `L_i` 와 (종목 수익률이 없을 때) 공분산의 원천. 선택 `<inputs>/returns.csv`(종목 일별 수익률, 열 이름 대문자화).
- `<inputs>/assemble_report.json` 의 `sources[테마].thesis`(제안 행의 `thesis_snapshot`).
- `asof` 문자열(없으면 `asof_or_today` → 오늘), 자본·클러스터 상한(CLI 인자). DuckDB·LLM·환경변수(경로 설정 외)는 쓰지 않는다.

**변환** (`build_portfolio`)
1. 후보 테마가 `themes.yaml` 에 없으면 `ValueError`.
2. `_eligibility`: `portfolio_eligible=false` 또는 `c < MIN_CONFIDENCE` 면 제외(사유를 경고로), 남은 테마의 c 를 λ = 0.3 으로 압축.
3. 결측일 0 채움 일수(`filled_gap_days`)를 경고로, `scenario_losses_for_themes` 로 전 후보 테마의 `L_i`, 편입 테마의 `L_i` 불가 사유와 케이스 표 부재를 경고로.
4. 편입 종목이 있으면 공분산(종목 수익률 우선, 아니면 테마 지수 사상 + 고유분산 누락 경고) → `optimize.solve` → 완화·상태·C4·C1·경계 경고 → 테마 지수 경로면 `equalize_uninformed_themes`(솔버 `bounds` 안에서만) → **실리는 비중**으로 ENB.
5. 종목마다 `build_position_plan`(비중 0 포함), 앵커 비중은 바벨 라벨이 있을 때만.
6. 테마 행과 축 1 경고, `extra`(클러스터 상한·자본·C4·라벨·메운 일수·Tier-2 예산 역산).

**출력** (`write_outputs` · `run_portfolio`)
- `state/portfolio/<asof>/weights.csv` — ticker·theme·role·목표·3단 비중·진입·2·3단 가격·유효 Tier-2 가격·하락률·규칙·시간 스탑.
- `plan.md`(`plan.render_plan`), `diagnostics.json`(`write_snapshot`).
- `emit_positions` 면 `positions-proposal.yaml|.md`(`positions.emit_positions_proposal`). `state/positions.yaml` 은 쓰지 않는다.

**오류·종료 코드**: `InputError`·`RiskInputError`·`ProposalError`·`LadderError` 는 `RefusedInput`(exit 1). `ValueError`(모르는 테마, 공분산 원천 없음, `--cluster-cap` 형식, emit + no-write)와 `OptimizeError`(`RuntimeError`)는 `MsaError` 가 아니어서 `cli_guard` 가 종료 코드로 바꾸지 않는다. 월간 케이던스는 `except Exception` 으로 잡아 portfolio 단계를 `failed` 로 기록한다.

## 불변식·규칙

- **§8**: "자동 주문은 없다 … 주문은 사람이 낸다" — 파일만 쓴다. 제안도 `state/positions.yaml` 밖에 둔다.
- **§1**: 동일가중 되돌림은 "모델이 구분하지 못한다는 사실을 표시하는 것" 이지 값 탐색이 아니라는 근거(2026-08-25 실측: 되돌려도 분산·목적값이 비트 단위로 같음)를 docstring 에 적는다. C6 편입선은 `l3.gates` 값 그대로다.
- **§2**: 편입 제외·`L_i` 불가·케이스 표 부재·결측일 채움·고유분산 누락(부분 결측 포함)·C4 미적용·ADV 누락·완화·부정확 상태·되돌리지 못한 테마를 전부 경고로 센다. 앵커 비중 0 과 "라벨 없음" 을 구분한다.
- **§4**: 종목은 L4 picks 그대로다. L5 는 비중만 정하고 후보를 추가하지 않는다.

## 심층 리뷰

1. **[위험 · VERIFIED] 사람이 고칠 입력 오류 여럿이 트레이스백으로 끝난다.** `build_portfolio` 의 `raise ValueError(f"themes.yaml 에 없는 테마: {unknown}")`, `_covariance` 의 `raise ValueError("테마 EW 수익률도 종목 수익률도 없다 …")`, `cluster_caps_from_args` 의 `ValueError`(형식·범위, `float(cap)` 실패 포함), 그리고 `optimize.OptimizeError` 는 모두 `MsaError` 가 아니다. 같은 모듈이 쓰는 `InputError`·`RiskInputError` 는 `RefusedInput` 이라 exit 1 로 정리되는데, 이것들만 `msa portfolio` 에서 스택 트레이스가 된다. 성격은 전부 "입력을 고쳐라" 다.
2. **[버그 의심 · VERIFIED] 월간 케이던스에서 제안 실패가 이미 쓴 계획서를 "실패" 로 만든다.** `run_portfolio` 는 `write_outputs` 로 `plan.md`·`weights.csv`·`diagnostics.json` 을 먼저 쓰고, 그 뒤 `emit_positions_proposal` 을 부른다. 편입 종목 하나라도 `entry_price` 가 없으면 `ProposalError` 가 나고, `pipeline/run.py` 는 `run_portfolio(..., emit_positions=True)` 를 감싼 `except Exception` 에서 portfolio 단계를 `failed` 로 기록하고 `result.portfolio` 를 채우지 않은 채 반환한다. 디스크에는 완성된 계획서가 있는데 케이던스 리포트는 실패만 말하고 그 경로를 싣지 않는다. 제안 실패를 별도 단계(또는 경고)로 분리해야 산출물과 보고가 일치한다.
3. **[위험 · SUSPECTED] 기준일이 실행일이다.** `asof=asof_or_today(asof)` 라 인자 없이 돌리면 오늘 날짜가 산출 디렉터리 이름·계획서 머리·시간 스탑의 기준이 된다. 테마 지수와 `L_i` 의 "현재 낙폭" 은 스토어 기준일(2026-09-10 에서 멈춤)까지의 데이터이고, `ts_asof` 로 자르는 것은 그보다 늦은 날짜에 아무 효과가 없다. CLAUDE.md 의 "오늘 기준인 척하지 않는다" 를 지키려면 데이터 끝 날짜(예: `daily_ew.index.max()`)를 진단과 계획서 머리에 함께 실어야 한다. 시간 스탑이 실행일 기준으로 밀리는 문제는 `ladders` 리뷰 관찰 6 과 같다.
4. **[개선 · VERIFIED] 진단의 공분산 블록에 δ 추정 표본 수가 없다.** `diagnostics()` 의 `"covariance"` 는 `source`·`lookback`·`n_obs`·`shrink`·`window`·`notes` 만 싣고 `shrink_n_obs` 는 싣지 않는다. 테마 경로에서는 `risk.map_theme_cov_to_stocks` 가 그 값을 이미 `None` 으로 떨어뜨린다(`risk` 리뷰 관찰 3). `"shrink": f"constant-correlation δ={self.cov.shrink_delta}"` 도 문자열이라 기계가 δ 를 다시 파싱해야 한다.
5. **[개선 · VERIFIED] 고유분산이 일부만 있는 테마는 되돌림 대상에서 통째로 빠진다.** `have_idio = {p.theme for p, v in … if v}` 는 테마 안에 고유분산이 있는 종목이 **하나라도** 있으면 그 테마를 건너뛴다. 그 테마 안에서 고유분산이 없는 종목들끼리는 여전히 서로 구분되지 않으므로(상관 1, 같은 계수), 솔버가 그들 사이에 낸 차이는 docstring 이 말하는 "수치 잡음" 그대로 계획서에 실린다. 경고(`_covariance` 의 부분 결측 경고)는 남지만 "종목별 차이를 정보로 읽지 마라" 문구는 이 경우 붙지 않는다.
6. **[좋은 점 · VERIFIED] 동일가중 되돌림이 솔버가 건 구간을 지킨다.** `band = {m.ticker: (bounds or {}).get(m.ticker, (0.0, CAP_STOCK)) …}` 로 C4 유동성 상한과 `min_weight` 하한을 넘는 테마는 건드리지 않고 "되돌리지 못한 테마" 로 적는다(2026-08-26 리뷰 사례, `test_equalize_respects_the_liquidity_bound_not_just_the_cap`). 종목 수익률 경로에서는 부르지 않는다.
7. **[좋은 점 · VERIFIED] ENB 를 실제로 실리는 비중에 잰다.** 솔버 원본이 아니라 되돌림 뒤 `weights` 로 `effective_number_of_bets` 를 부른다(2026-09-06 리뷰, `test_enb_is_measured_on_the_weights_that_ship`).
8. **[좋은 점 · VERIFIED] 제안 행의 thesis 경로를 기계가 채운다.** `_thesis_paths` 가 `assemble_report.json` 에서 경로를 읽고, 파일이 없거나 모양이 다르면 빈 dict 와 경고 로그로 사람 몫으로 돌린다. `--emit-positions` 와 `--no-write` 의 조합은 CLI 와 함수 양쪽에서 거부한다.

## 테스트

- `tests/test_l5_portfolio.py`(50개 중 조립 관련): `test_build_portfolio_end_to_end`, `test_build_portfolio_no_cases_file_is_flagged`, `test_build_portfolio_all_excluded`, `test_weights_csv_tier2_columns_are_one_pair`, `test_equalize_uninformed_themes_removes_solver_noise`, `test_equalize_respects_the_per_name_cap`, `test_equalize_respects_the_liquidity_bound_not_just_the_cap`, `test_equalization_is_skipped_when_sigma_came_from_stock_returns`, `test_enb_is_measured_on_the_weights_that_ship`.
- `tests/test_l5_positions.py`: `test_emit_from_real_build_portfolio`, `test_run_portfolio_emit_hook`, `test_cli_emit_positions_option`. `tests/test_pipeline_assemble.py`·`tests/test_pipeline_run.py` 가 케이던스 경로를 잰다.
- **빈틈**: `ValueError`/`OptimizeError` 의 CLI 종료 코드(관찰 1), 제안 실패 시 케이던스 보고(관찰 2), 데이터 기준일 표기(관찰 3), 부분 고유분산 테마(관찰 5).
