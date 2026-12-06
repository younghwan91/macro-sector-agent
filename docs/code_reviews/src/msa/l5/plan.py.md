# src/msa/l5/plan.py

`PortfolioResult` 를 `docs/07-portfolio.md` §6 형식의 사람용 매매계획서(`plan.md`) 텍스트로 렌더링하는 모듈이다. 문서 예시에 더해 M6 완료 기준이 요구하는 λ·ENB(p₁₂₃)·MDD 두 방식과 구속 항·`L_i` 두 항·c 의 산출 주체·축 1 적용 가능 여부·완화 단계·C4 적용 여부를 싣는다.
L5 의 마지막 렌더러다. `run.write_outputs` 가 `plan.md` 로 쓰고, `msa portfolio`(`cli.py`)가 같은 텍스트를 표준 출력에 찍는다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `RULE` | `"─" * 78` | 상수 | — | 내부 |
| `render_plan` | `(res: PortfolioResult)` | `str` | — | `run.write_outputs`, `cli.py`(`portfolio`), 테스트 |

나머지(`_loss_line`·`_tier2_budget_text`·`_c4_text`·`_tier2_text`·`_position_block`·`_theme_header`)는 비공개다.

## 데이터 흐름

**입력**: `PortfolioResult`(해·테마 행·포지션 계획·공분산·ENB·경고·`extra`). 파일·DB·환경변수를 읽지 않는다.

**변환** (출력 순서)
1. 머리: `포트폴리오 계획 · {asof} · 자본 대비`, MDD 사용률 `max(k·σ_p, Σw·L)` / 예산, ENB·p₁₂₃, 두 MDD 방식과 구속 항, 앵커:토크(라벨 없으면 "라벨 없음 (L4 미지정)"), 현금·총투자·1단 실투입, C4 적용 여부, Tier-2 예산 역산(`extra["tier2_budget"]`), μ·λ, 솔버·상태·완화, Σ 출처·룩백·δ·창.
2. 테마 블록마다: 머리(c·출처·c̃·축1), `L` 줄(두 항과 구속 항, 또는 계산 불가 사유), 편입 테마면 종목 블록(목표·사다리 3단 비중과 비율·분할 표기, 진입·2단·3단 가격, "2·3단은 무효화 0건 AND 트리거 충족 시에만" + 1단 무트리거 설명, Tier1 무효화 조건 줄별, Tier2·시간 스탑, TP1·TP2·러너, 트리거, L4 메모).
3. 축 1 가능/불가 목록과 유니버스 비율, 확신도 출처 목록, 경고 전부 + ENB 해석 + 클래스·클러스터 합계, 마지막 줄 "이 문서는 측정값과 명시된 가정이다. 주문은 사람이 낸다 (CLAUDE.md §8)".

**출력**: 문자열. 파일 쓰기는 호출자.

**오류 경로**: 없음. `_loss_line` 의 `assert` 는 `computable` 이면 두 항이 있다는 `risk.scenario_loss` 의 불변식에 기댄다.

## 불변식·규칙

- **§7**: 기대수익·승률·수익 배수 같은 성과 수치를 싣지 않는다(머리말이 명시). 싣는 것은 비중·가격·낙폭·예산 사용률 같은 측정값과 가정이다.
- **§8**: 마지막 줄이 "주문은 사람이 낸다" 이다.
- **§5**: 무효화 조건을 한 줄로 이어 붙이지 않고 줄마다 찍어 조치(exit/halve/freeze_ladder)가 섞여 읽히지 않게 한다(2026-08-25: 11건 중 9건이 청산이 아닌 조치).
- **§2**: `L_i` 를 못 만든 이유, C4 미적용, 완화, 앵커 라벨 부재를 본문에 적는다 — "0" 과 "재지 못함" 을 구분한다.

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 클래스 상한이 걸리지 않은 해에도 "(상한 55%)" 를 찍는다.** `out.append(f"  · cycle_class {t} 합계 {_pct(w)} (상한 55%)")` 는 문자열 상수다. 완화 1·2단 해(`s.relaxed` 에 `"C3"`)는 C3 세 상한을 아예 걸지 않았으므로, 클래스 합계가 70% 인 해에도 "(상한 55%)" 가 함께 찍혀 상한을 어긴 것처럼, 혹은 상한이 걸린 것처럼 읽힌다. `optimize.CAP_CLASS` 를 쓰고 `with_c3` 여부(`"C3" in s.relaxed`)로 "(C3 완화 — 상한 미적용)" 을 구분해야 `Solution.bounds` 가 지킨 원칙("솔버가 실제로 건 구간만 말한다")과 일관된다.
2. **[개선 · VERIFIED] 규칙 수치가 문자열에 박혀 있다.** `_tier2_text` 의 `"평단 −35% 는 …"`·`"(평단 −35% = …)"`·`"자본 8% 규칙이 먼저"`, `_c4_text` 의 `"10%·ADV20"` 은 `ladders.TIER2_FROM_AVG`·`TIER2_CAPITAL_LOSS`, `optimize.LIQ_FRACTION_OF_ADV` 를 읽지 않는다. 같은 파일의 `_tier2_budget_text` 는 `extra["tier2_budget"]` 에서 값을 읽어 찍는다. 선언값이 바뀌면 계획서의 문구만 옛 값을 말하게 된다.
3. **[위험 · SUSPECTED] 머리의 날짜가 데이터 기준일이 아니다.** `포트폴리오 계획 · {res.asof}` 의 `asof` 는 `run_portfolio` 가 `asof_or_today(asof)` 로 채운 실행일이다. CLAUDE.md 는 "리포트의 낙폭·가격은 스토어 기준일 기준이라고 적는다 — 오늘 기준인 척하지 않는다" 를 요구하고, 스토어는 2026-09-10 에 멈춰 있다. Σ 줄의 `window` 끝 날짜가 데이터 끝을 간접적으로 보여 주지만, `L` 줄의 "현재 −x%" 와 진입가가 어느 날짜 기준인지는 계획서에 없다.
4. **[개선 · VERIFIED] δ 가 형식 없이 찍힌다.** `상수상관 축소 δ={res.cov.shrink_delta}` 는 표본 추정값을 그대로 넣어 `δ=0.31872946512` 같은 긴 소수가 나온다. 다른 수치는 모두 `_pct`·`:.2f` 로 자릿수를 맞춘다.
5. **[개선 · VERIFIED] 분할 1단이 비중 줄에 반영되지 않는다.** `", 1단 25+25 분할"` 은 표기만 붙고, 같은 줄의 사다리 비중 `{_pct(lw[0])}` 는 나누지 않은 값이다(`ladders` 리뷰 관찰 4). 사람이 25+25 가 1단 비중의 반씩인지 목표의 25% 씩인지 계획서만으로는 알 수 없다.
6. **[좋은 점 · VERIFIED] 라벨 부재를 배분 결정으로 단언하지 않는다.** `anchor_share is None` 이면 "라벨 없음 (L4 미지정)" 으로 적고, `앵커 : 토크 = 0 : 100` 으로 바벨 붕괴를 단언하지 않는다.
7. **[좋은 점 · VERIFIED] Tier-2 는 적용된 규칙의 가격과 하락률을 짝으로 낸다.** `_tier2_text` 가 유효 스탑을 먼저 찍고 진 규칙은 "더 멀다" 로 뒤에 둔다 — 가격과 %가 서로 다른 규칙을 가리키지 않는다(`test_plan_tier2_line_names_the_applied_rule`).
8. **[좋은 점 · VERIFIED] 1단이 트리거를 요구하지 않는다는 설계와 그 예외를 사람 몫으로 적는다.** "1단은 트리거를 요구하지 않는다 (docs/07 §3 …) … 1단도 보류할지는 사람이 정한다 (docs/19)" — 기계가 판단을 대신하지 않는다.

## 테스트

- `tests/test_l5_portfolio.py`: `test_build_portfolio_end_to_end`(계획서 본문), `test_build_portfolio_no_cases_file_is_flagged`, `test_build_portfolio_all_excluded`, `test_plan_tier2_line_names_the_applied_rule`, `test_plan_prints_l4_notes_when_present`, `test_invalidation_action_reaches_the_plan`, `test_thesis_head_shows_the_entry_condition`.
- **빈틈**: C3 완화 해의 클래스 상한 표기(관찰 1), 데이터 기준일 표기(관찰 3)를 재는 테스트가 없다.
