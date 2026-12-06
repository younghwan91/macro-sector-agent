# src/msa/l5/optimize.py

`docs/07-portfolio.md` §2 의 포트폴리오 정식화를 `cvxpy` SOCP 로 푸는 모듈이다. 목적함수는 `Σ c̃_t·μ_i·w_i`(μ 균등), 제약은 C1-(i) 변동성 MDD 원뿔, C1-(ii) 시나리오 손실 부분합, C3 종목·테마·클래스 상한, C4 유동성, C5 현금 하한, C6 확신도 필터(풀기 전)와 선택 클러스터 상한이다. infeasible 이면 C3 → C1 예산 순으로 완화한다.
L5 의 중심이다. `run._solve_and_report` 가 `Problem` 을 만들어 `solve` 를 부르고, 해(`Solution`)가 사다리·계획서·진단으로 흐른다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `MDD_BUDGET`·`MDD_K`·`CAP_STOCK`·`CAP_THEME`·`CAP_CLASS`·`LIQ_FRACTION_OF_ADV`·`CASH_FLOOR` | `.30`·`2.2`·`.15`·`.35`·`.55`·`.10`·`.15` | 상수 | — | `run`, `plan`, `basis.py` |
| `MIN_CONFIDENCE` | `= l3.gates.PORTFOLIO_MIN_CONFIDENCE` | 상수 | — | `run._eligibility` |
| `LAMBDA_COMPRESS`·`MU_METHOD`·`RELAX_BUDGETS`·`SOLVER_PREFERENCE` | `0.30`·`"(a) 균등"`·`(.35,.40,.45,.50)`·CLARABEL→SCS→ECOS | 상수 | — | `run`, 내부 |
| `OptimizeError` | `RuntimeError` | 예외 | — | `solve`, `_build`, `_pick_solver` |
| `c4_active` | `(capital_usd)` | `TypeGuard[float]` | — | `_build`, `_finish`, `run`, `plan` |
| `compress_confidence` | `(c, lam=0.3)` | `dict` | `ValueError`(λ 범위) | `run._eligibility_and_c_tilde` |
| `Problem` | frozen — tickers·themes·classes·clusters·coef·sigma·scenario_loss·adv20·min_weight·capital·min_gross·cluster_caps·budget·k | — | `ValueError`(길이·n=0) | `run._solve_and_report`, 테스트 |
| `Solution` | frozen — weights·status·solver·stage·relaxed·budget_used·mdd_*·c4_*·gross·cash·그룹 합·binding_caps·bounds + `as_dict()` | — | — | `run`, `plan` |
| `solve` | `(p, *, relax=True)` | `Solution` | `OptimizeError` | `run._solve_and_report`, 테스트 |

## 데이터 흐름

**입력**: `Problem`(종목 순서로 정렬된 계수·공분산·`L_i`·ADV·하한·자본). 파일·DB·환경변수를 읽지 않는다. 설치된 원뿔 솔버 목록(`cp.installed_solvers()`)에 의존한다.

**변환**
1. `_pick_solver`: CLARABEL → SCS → ECOS 중 첫 설치본. 없으면 `OptimizeError`.
2. `_build(with_c3)`: `w ≥ 0`, C5 `Σw ≤ 0.85`, (선택) `Σw ≥ min_gross`, 하한 `w ≥ min_weight`, C1-(i) `k·‖Σ^{1/2}w‖₂ ≤ budget`, C1-(ii) `L·w ≤ budget`(L 있는 종목만), C3 세 상한(with_c3 일 때), C4 `w ≤ 0.10·ADV/capital`(자본·ADV 있을 때), 클러스터 상한(모르는 이름이면 `OptimizeError`). `budget` 은 `cp.Parameter` 라 완화 2단에서 문제를 다시 만들지 않는다.
3. `solve`: 0단(전부) → 1단(C3 제거) → 2단(C3 제거 + 예산 0.35~0.50). 상태가 `optimal`·`optimal_inaccurate` 인 첫 시도를 채택. 전부 실패면 `OptimizeError`.
4. `_finish`: `σ_p`, `k·σ_p`, 시나리오 부분합, 어느 C1 이 경계인지(`tol = 1e-4`), C4 적용·누락, 경계에 붙은 상한, 그룹 합, 종목별 실제 허용 구간(`bounds`).

**출력**: `Solution`(메모리). `as_dict()` 가 `diagnostics.json` 의 `solution` 이 된다.

**오류·종료 코드**: `OptimizeError` 는 `RuntimeError`, `Problem.__post_init__`·`compress_confidence` 는 `ValueError` 다. 어느 것도 `MsaError` 가 아니어서 `cli_guard` 가 종료 코드로 바꾸지 않는다(관찰 1).

## 불변식·규칙

- **§1**: 모든 상한·예산·k·λ 가 선언값이고 `basis.py` 에 등록돼 있다(λ·완화 예산은 제외 — 관찰 4). 완화 순서 C3 → C1 은 `docs/09` §5 로 고정, 예산은 0.50 을 넘기지 않는다. 이 리뷰는 값의 조정을 제안하지 않는다.
- **§2**: L 이 없는 종목은 C1-(ii) 합에서 빠지되 `scenario_missing` 으로 센다. ADV 가 없는 종목은 `c4_skipped` 로 센다. 완화는 `relaxed` 로 남는다. `bounds` 는 "솔버가 실제로 건 구간" 이라 C3 를 뺀 해에는 종목 상한을 `None` 으로 적는다.
- **C6**: 편입선은 `l3.gates` 의 값을 그대로 쓴다 — 새 값을 만들지 않는다.
- **§8**: 비중을 낼 뿐 주문을 만들지 않는다.

## 심층 리뷰

1. **[위험 · VERIFIED] 사람에게 "입력을 고쳐라" 라고 말하는 예외가 트레이스백으로 끝난다.** `OptimizeError(RuntimeError)` 의 메시지는 "하한(min_weight·min_gross)이 C5·C4 와 양립하지 않는다 — 입력을 고쳐라" 로, 성격상 `RefusedInput`(exit 1)이다. 같은 계층의 `InputError`·`LadderError`·`RiskInputError`·`ProposalError` 는 모두 `RefusedInput` 을 상속하는데 이 클래스만 아니다. 클러스터 상한 이름 오타(`클러스터 상한 'x': 후보에 그 클러스터가 없다`)도 같은 경로다. `msa portfolio` 에서는 스택 트레이스가 나오고, 월간 케이던스(`pipeline/run.py`)에서는 일반 예외로 잡힌다.
2. **[위험 · VERIFIED] 1단 완화가 C3 세 상한을 모든 종목에서 한꺼번에 뺀다.** `_build(p, with_c3=False)` 는 종목·테마·클래스 상한을 통째로 걸지 않는다. infeasible 의 원인이 한 종목의 `min_weight` 이어도 나머지 종목의 15% 상한과 테마 35%·클래스 55% 상한까지 사라진다. 목적함수가 선형(`coef @ w`)이므로 남은 구속은 C1·C4·C5 뿐이고, 해는 계수가 가장 큰 테마로 몰릴 수 있다(예: σ = 0.3 인 종목은 C1-(i)만으로 `w ≤ 0.30/(2.2·0.3) ≈ 0.45`). docs/09 §5 가 "C3 를 내린다" 고 한 것을 "제거" 로 구현한 것이며, 그 결과 `ladders` 의 자본 8% 규칙이 깨어나는 것도 이 경로뿐이다. 경고(`infeasible → 완화 1단: C3`)는 남지만, 집중 정도는 계획서의 클래스 합계 줄과 ENB 로만 보인다.
3. **[개선 · VERIFIED] L5 가 L3 를 임포트한다.** `from msa.l3.gates import PORTFOLIO_MIN_CONFIDENCE` 는 `msa.l3.contracts` 를 거쳐 `msa.l1.scan`·`pandas` 까지 끌어온다. `pipeline/__init__.py` 머리말은 "계층 패키지(`l4`·`l5`·`l3`)는 서로 임포트하지 않는다는 규약(`msa.l5` 머리말)" 이라고 적는다. 값의 단일 출처를 지키려는 의도(2026-08-28)는 맞지만, 그 값을 계층 중립 모듈(예: `msa.thesis` 나 `basis`)에 두면 규약과 단일 출처를 둘 다 지킬 수 있다.
4. **[개선 · VERIFIED] λ 와 완화 예산이 basis 레지스트리에 없다.** `basis.py` 의 `_L5O` 항목은 MDD_BUDGET·MDD_K·CAP_*·LIQ·CASH·MIN_CONFIDENCE 를 등록하지만 `LAMBDA_COMPRESS = 0.30` 과 `RELAX_BUDGETS` 는 없다. 머리말은 "λ = 0.3 선언값", "5%p 씩, 선언" 이라고만 적고 근거 문헌이나 "근거 없음" 표기가 없다. §1 의 "근거가 없으면 없다고 적는다(`NoBasis`)" 가 이 둘에서 비어 있다.
5. **[개선 · VERIFIED] `optimal_inaccurate` 를 해로 받는다.** `_try_solve` 는 `("optimal", "optimal_inaccurate")` 를 같은 성공으로 본다. `run` 이 "솔버 상태 … 해의 정밀도를 의심하라" 경고를 붙이므로 숨기지는 않지만, 다음 솔버(SCS 등)로 다시 풀어 보는 경로는 없다. 경계 판정 `tol = 1e-4` 는 부정확 해에서 `binding_caps` 를 틀리게 낼 수 있다.
6. **[좋은 점 · VERIFIED] 완화 시 문제를 다시 만들지 않는다.** `budget` 을 `cp.Parameter` 로 두고 C3 포함/제외 두 문제만 캐시한다(`built: dict[bool, _Built]`). `Problem` 의 `loss_vec`·`sigma_half` 도 `cached_property` 다.
7. **[좋은 점 · VERIFIED] `bounds` 가 솔버가 실제로 건 구간만 말한다.** C3 를 뺀 해에서 `CAP_STOCK` 을 적지 않도록 주석과 함께 고쳤고(`test_bounds_report_no_cap_when_c3_was_relaxed`), C4 는 자본·ADV 가 있을 때만 상한이 된다. 소비자(`run.equalize_uninformed_themes`)가 제약을 다시 유도하지 않는다.
8. **[좋은 점 · VERIFIED] C4 적용 판정이 한 함수다.** `c4_active` 가 `0.0` 과 `None` 을 같은 뜻으로 묶어, 제약은 안 걸고 진단은 `true` 라던 2026-09-06 불일치를 막는다(`test_zero_capital_is_the_same_as_no_capital`).

## 테스트

- `tests/test_l5_portfolio.py`: `test_compress_confidence_preserves_mean_and_shrinks_spread`, `test_solve_toy_known_solution_caps_bind`, `test_solve_scenario_constraint_is_conservative_side`, `test_solve_vol_constraint_binds_when_sigma_large`, `test_solve_theme_and_class_caps`, `test_solve_liquidity_c4_and_skip_reported`, `test_relaxation_order_c3_then_c1`, `test_cluster_cap_optional`, `test_solution_bounds_carry_the_liquidity_limit`, `test_bounds_report_no_cap_when_c3_was_relaxed`, `test_zero_capital_is_the_same_as_no_capital`.
- `tests/test_basis.py` 가 등록 상수의 값을 대조한다.
- **빈틈**: `OptimizeError` 의 CLI 종료 코드(관찰 1), C3 완화 후 집중 정도(관찰 2), `optimal_inaccurate` 해의 경계 판정(관찰 5).
