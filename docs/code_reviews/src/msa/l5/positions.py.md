# src/msa/l5/positions.py

L5 매매계획(`ladders.PositionPlan`)을 `msa check` 가 읽는 `positions.yaml` 모양(`ops.state_files.Position`)으로 옮겨 **미체결 제안**(`status: proposed`)을 만드는 모듈이다. 산출은 `state/portfolio/<asof>/positions-proposal.yaml` 과 승격 체크리스트 `positions-proposal.md` 이고, `state/positions.yaml` 은 절대 쓰지 않는다.
L5 산출의 선택 단계다(`msa portfolio --emit-positions`, 월간 케이던스는 항상 켠다). 사람이 체결 후 행을 `state/positions.yaml` 로 옮겨 `open` 으로 올리면 운영 계층(`ops/check.py`)이 점검한다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `PROPOSAL_YAML`·`PROPOSAL_MD` | 파일 이름 | 상수 | — | `write_positions_proposal`, `cli.py` 안내 |
| `TP_FRACTION` | `1/3` | 상수 | — | `_tp_levels` |
| `ProposalError` | `RefusedInput, ValueError` (exit 1) | 예외 | — | 전 함수 |
| `position_from_plan` | `(p, *, asof, thesis_snapshot=None, journal_entry=None)` | `Position` | `ProposalError`(진입가 없음) | `proposal_from_portfolio`, 테스트 |
| `proposal_from_portfolio` | `(result, *, asof=None, thesis_snapshots=None, journal_entries=None)` | `PositionsFile` | `ProposalError` | `emit_positions_proposal`, 테스트 |
| `write_positions_proposal` | `(pf, out_dir)` | `Path` | `ProposalError`(positions.yaml 옆) | `emit_positions_proposal`, 테스트 |
| `emit_positions_proposal` | `(result, out_dir, *, thesis_snapshots=None, journal_entries=None)` | `Path` | `ProposalError` | `run.run_portfolio`(`emit_positions=True`) |

## 데이터 흐름

**입력**: `PortfolioResult.positions`, 테마별 thesis 스냅샷 경로(`run._thesis_paths` 가 `<inputs>/assemble_report.json` 에서 읽음), 선택 저널 경로. 환경변수·DB·LLM 은 쓰지 않는다.

**변환**
1. `proposal_from_portfolio`: 목표 비중 > 0 인 계획만 고르고, 하나라도 진입가가 없거나 ≤ 0 이면 **전체**를 거부한다.
2. `position_from_plan`: role 을 `anchor|torque` 로 사상(원 role 은 note), 사다리 3단(`weight=f`, `trigger_pct=(0, 0.13, 0.23)`, 가격), **1단만 체결된 시점**의 Tier-2 — `tier2_rules(entry, target_weight × f₀)` 의 유효 스탑과 그 규칙 라벨(`avg_minus_35`/`capital_8pct`), 시간 스탑·horizon, TP1 `min(+2R, P50)`·TP2 `min(P75, 고점 50% 회복)`·러너, 러너 트레일·이평 주수, 스냅샷·저널 경로, note(채울 것 목록·완납 시 Tier-2·role 사상·분할·Tier-1 무효화 문구).
3. `write_positions_proposal`: 디렉터리 이름이 `state` 이거나 `positions.yaml` 이 이미 있는 곳이면 거부, 아니면 YAML + 체크리스트 MD 를 쓴다.

**출력**: `<out_dir>/positions-proposal.yaml`, `<out_dir>/positions-proposal.md`.

**오류·종료 코드**: `ProposalError`(exit 1). 월간 케이던스에서는 `run_portfolio` 를 감싼 `except Exception` 이 잡아 portfolio 단계를 `failed` 로 기록한다(`run` 리뷰 관찰 2).

## 불변식·규칙

- **§8**: 주문도 체결 반영도 만들지 않는다. `state/positions.yaml` 을 쓰지 않고, 그 파일이 있는 디렉터리에는 제안도 쓰지 않는다(구조적 차단).
- **§2**: 진입가가 없으면 기본값을 넣지 않고 전체를 거부한다("절반짜리 제안은 사람이 합칠 수 없다"). 사람이 채울 필드(`thesis_snapshot`·`journal_entry`)를 note 에 적는다.
- **§5**: Tier-1 은 가격이 아니므로 무효화 문구를 note 에 옮겨 사람이 thesis 와 대조하게 한다.
- **§1**: 새 숫자를 만들지 않는다 — 전부 `ladders` 상수와 `PositionPlan` 값이다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 한 행 안에서 스탑과 TP1 이 서로 다른 R 을 쓴다.** `tier2_stop_price=leg1_rules.effective` 는 1단만 체결된 시점(평단 = 진입가)의 스탑, 즉 대개 `e × 0.65` 다. 반면 TP1 가격은 `_tp_levels` 가 `p.tp1_price` 를 그대로 쓰는데, 이 값은 `ladders.build_position_plan` 에서 **완납 평단** 기준 유효 스탑으로 잰 `R = e − e·rules.effective` 로 만든 `e + 2R` 이다. 50/30/20 사다리면 완납 스탑이 초기가 −40.5% 라 TP1 = `e × 1.81` 인데, 이 행의 스탑으로 다시 재면 `R = 0.35e` 이고 +2R 은 `e × 1.70` 이다. docs/07 §5 의 "R = 초기 진입가 − Tier-2 스탑가" 를 한 파일 안에서 두 방식으로 적용한 셈이다. 어느 쪽이 맞는지는 문서의 결정이지만, 지금은 YAML 만 보는 사람이 스탑과 TP1 에서 R 을 역산하면 맞지 않는다.
2. **[개선 · VERIFIED] 체크리스트 4단계가 규칙을 하나로 단정한다.** `"체결가가 진입가와 다르면 \`entry_price\` 와 \`tier2_stop_price\`(평단 −35%) 도 고친다"` 는 `tier2_basis: capital_8pct` 행에도 똑같이 찍힌다. 1단 비중이 0.2286 을 넘는 경우(C3 완화 해에서만 가능 — `optimize` 리뷰 관찰 2)에는 틀린 안내다. note 의 "두 규칙 … 중 먼저 오는 쪽으로 갱신한다" 와도 어긋난다.
3. **[개선 · VERIFIED] 머리말이 저널 규칙을 근거로 든다.** `"(\`CLAUDE.md\` §6·§8: 주문도, 체결 반영도 사람의 일이다 …)"` 의 §6 은 "결정 저널은 append-only" 이고 포지션 파일과 무관하다. 근거는 §8 하나다.
4. **[개선 · VERIFIED] 분할 1단이 사다리 단계로 표현되지 않는다.** `split_first_leg` 은 note 의 "1단은 25%+25% 분할 (M 축 낮음)" 문구로만 가고, `ladder` 는 여전히 1단 하나(`weight=f[0]`)다. `msa check` 의 체결 상태 계산(`ops/check.py` → `tier2_rules`)은 1단을 한 번의 체결로 본다.
5. **[좋은 점 · VERIFIED] 1단 시점의 Tier-2 를 `msa check` 와 같은 함수로 낸다.** `tier2_rules(e, p.target_weight * f[0])` 로 가격과 라벨을 함께 정하고, 완납 시 값은 note 에 남긴다. 라벨과 가격이 어긋나 사람이 오지목되는 일을 막는다(`test_tier2_capital_rule_reaches_positions_yaml_and_check`).
6. **[좋은 점 · VERIFIED] 실제 포지션 파일을 구조적으로 보호한다.** `if d.name == "state" or (d / "positions.yaml").exists(): raise ProposalError(...)` 로 제안이 실제 파일 옆에 놓이는 경로를 막고, 테스트(`test_write_roundtrip_and_never_touches_positions_yaml`)가 잰다.
7. **[좋은 점 · VERIFIED] 진입가가 하나라도 없으면 전체를 거부한다.** 일부만 쓰면 사람이 빠진 행을 모르고 승격할 수 있다는 이유가 docstring 에 있다.

## 테스트

- `tests/test_l5_positions.py`(13개): 선언값 사상, TP2 manual·role 사상, 진입가 없음 거부, 비중 0 제외·저널 연결, 왕복·`positions.yaml` 불가침, 저널 없는 open 거부, `msa check` 의 proposed 행 처리(단독·혼합), 실제 `build_portfolio` 에서 방출, `run_portfolio` 훅, CLI 옵션, 자본 8% 규칙 전달, 순수성.
- **빈틈**: 스탑과 TP1 의 R 일관성(관찰 1), `capital_8pct` 행의 체크리스트 문구(관찰 2).
