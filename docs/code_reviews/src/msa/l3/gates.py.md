# src/msa/l3/gates.py

`docs/04-value-trap.md` §3(하드 게이트)·§3.1(`axis1_contested`)·§3.2(적용 불가 배선)·§4(`cycle_confidence`)를 기계적으로 적용하는 순수 함수 모듈이다. referee 는 축 2~5 판정만 내고, 이 모듈이 확신도와 게이트 상태(`passed`·`contested`·`rejected`)·편입 가능 여부를 계산한다.
L3 파이프라인의 referee 다음 단계이고, 같은 함수가 `schema._check_recompute` 의 재도출 대조에도 쓰인다. 편입선 `PORTFOLIO_MIN_CONFIDENCE` 는 L5 C6 이 그대로 가져다 쓴다(`l5/optimize.MIN_CONFIDENCE`).

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `VERDICTS` | `= AXIS_VERDICTS`(옛 이름) | 상수 | — | 재수출 |
| `CONF_BASE`·`PORTFOLIO_MIN_CONFIDENCE`·`DEATH_MARGIN`·`CONF_CAP_ON_DEATH`·`CAPEX_BELOW1_QTRS`·`DEBT_24M_TO_MCAP_MAX` | `0.5`·`0.5`·`0.15`·`0.35`(유도)·`8`·`0.5` | 상수 | — | `l3/pipeline`, `l3/schema`, `l3/roles`(`DEBT_24M_TO_MCAP_MAX`), `l5/optimize`, `basis.py` |
| `CONF_TERMS` | 8개 항 → 가감 | 상수 | — | `cycle_confidence` |
| `AxisVerdicts` | frozen 5축 + `as_dict()` | — | `ValueError`(enum 밖) | `l3/pipeline._judge`, `l3/schema._axis_verdicts` |
| `ConfidenceInputs` | frozen `(verdicts, capex_to_da_qtrs_below1, axis4_strong_cycle, axis5_severe, small_sample, short_hist)` | — | — | 좌동 |
| `ConfidenceResult` | frozen `(value, raw, terms, cap, notes)` | — | — | `l3/pipeline` |
| `cycle_confidence` | `(ci)` | `ConfidenceResult` | — | `l3/pipeline._judge`, `l3/schema._confidence_candidates`, `tests/test_l3_gates.py` |
| `ELIGIBILITY_SCOPE` | "가치 함정이 아니다 ≠ 지금 사도 된다" 문장 | 상수 | — | `GateResult.as_dict`, `tests/test_l3_schema.py` |
| `GateResult` | frozen + `as_dict()` | `dict` | — | `l3/pipeline` |
| `apply_gates` | `(verdicts, axis1, *, confidence, referee_ruling, referee_evidence_refs, referee_refs_valid, secular_risk, debt_24m_over_half)` | `GateResult` | — | `l3/pipeline._judge`, `l3/schema._gate_candidates`, 테스트 |
| `rejection_row` | `(*, theme_id, rejected_at, gate, cycle_confidence, scoreboard_rank, scan_dir)` | `dict` | — | `l3/pipeline._write_round_files`, 테스트 |
| `ContestedCount` | `(round_contested, carried_over, carried_over_themes, round_themes)` | — | — | `l3/pipeline.count_contested` |

## 데이터 흐름

**입력**: 5축 판정(축1 은 L1 `Axis1Inputs.verdict`, 축 2~5 는 referee), L1 스코어카드 값(`capex_to_da_qtrs_below1`·`small_sample`·`short_hist`·`cycle_class`), referee 의 `strong_cycle`·`severe`·`debt_maturity_24m_over_half`·`referee_ruling`·`referee_evidence_refs`. 파일·DB·LLM·환경변수를 읽지 않는다.

**변환 — `cycle_confidence`**
1. base 0.5 에 해당 항만 더한다: 축1 cycle +0.15 / warning −0.20, 축2 `capex_to_da_qtrs_below1 >= 8` +0.10, 축3 cycle +0.15 / warning −0.15, 축4 `strong_cycle AND cost_curve == cycle` +0.10, 축5 `severe OR terminal_risk == death` −0.15, 소표본 또는 짧은 이력 −0.10(한 번).
2. `not_applicable`·`contested` 는 가감 없이 note 만 남긴다.
3. [0,1] 클립 후, 축1 또는 축3 이 death 면 `CONF_CAP_ON_DEATH = 0.50 − 0.15` 로 상한. `round(_, 4)`.

**변환 — `apply_gates`** (평가 순서가 곧 규칙)
1. `axis1.contested or a1 == "contested"` → ruling·refs·refs 유효성 셋 다 있으면 `contested`(편입 불가), 아니면 `rejected`(path `hard_gate`).
2. 축1 death AND 축3 ∈ {warning, death} → `rejected`.
3. 축1 death OR 축3 death → `passed`·편입 불가.
4. 축1·축3 모두 `not_applicable` → `passed`·편입 불가(§3.2).
5. `secular_risk` 이고 축1·축3 이 모두 cycle 이 아님 → `passed`·편입 불가.
6. 그 외 `passed`, 편입 = `confidence >= 0.5`.
- 판정하지 않은 축 수, 축5 부채 플래그(자동 제외 아님), secular, 축1 적용 불가 → 축3 이 게이트를 쥔다는 사실을 `notes` 에 적는다.

**출력**: `ConfidenceResult`·`GateResult`(메모리). `GateResult.as_dict()` 가 thesis 의 `gate_result` 가 되고, `rejection_row()` 가 `rejections-pending.yaml` 행이 된다.

**오류 경로**: `AxisVerdicts.__post_init__` 의 `ValueError` 하나다. `MsaError` 가 아니므로 CLI 에서는 트레이스백이다(아래 관찰 3).

## 불변식·규칙

- **§1**: 모든 계수·임계가 선언이고 탐색하지 않는다. `CONF_CAP_ON_DEATH` 는 수가 아니라 "편입선 − 여유" 로 **유도**해, 편입선을 옮기면 사망 상한이 따라간다. 거시 순풍 항(+0.10)은 L2 제거로 입력이 사라져 항째 없다. 이 리뷰는 값의 조정을 제안하지 않는다.
- **§3·§3.1**: contested 는 ruling + 실재하는 증거 refs 가 없으면 기각으로 닫힌다("보류는 면제가 아니다").
- **§4**: 종목을 다루지 않는다. 축5 부채 플래그도 테마 단위 경고(`l4_survival_filter`)일 뿐 종목을 고르지 않는다.
- **§3.2 "적용 불가는 통과가 아니다"**: 축1·축3 동시 적용 불가는 편입 불가로 닫는다. 새 상태값을 만들지 않았다.
- `ELIGIBILITY_SCOPE` 가 "가치 함정이 아니다 ≠ 지금 사도 된다" 를 매 thesis 에 싣는다(§8 의 정신).

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 축2·축5 의 note 와 항이 서로 반대를 말할 수 있다.** 축2 항은 referee 판정과 무관하게 L1 값으로 붙는다(`if ci.capex_to_da_qtrs_below1 is not None and ci.capex_to_da_qtrs_below1 >= CAPEX_BELOW1_QTRS:`). 그런데 referee 가 `capital_cycle` 를 `not_applicable` 로 내면 같은 함수가 `"축2 not_applicable: 가감 없음 (04 §4 에 항 없음) — 이 축은 판정되지 않았다"` 를 note 에 넣는다. 결과 리포트에는 `axis2_capex_below1_8q +0.10` 행과 "축2 가감 없음" 문장이 함께 실린다. 축5 도 같다 — `if ci.axis5_severe or v.terminal_risk == "death":` 라 `severe=True`·`verdict=not_applicable` 이면 −0.15 와 "축5 가감 없음" 이 함께 나온다. 산술은 docs/04 §4 그대로이고 틀린 것은 note 다. note 를 "이 축의 판정은 없지만 L1 관측 항은 적용됐다" 로 쓰거나, 항이 붙었을 때는 note 를 생략해야 한다.
2. **[위험 · VERIFIED] referee 의 금지된 `death` 가 조용히 무시된다.** referee 프롬프트는 `capital_cycle`·`cost_curve` 에 death 를 내지 말라고 하지만(`roles.REFEREE_SYSTEM`), 스키마 enum(`REFEREE_VERDICTS`)은 death 를 허용한다. 이 모듈은 축2·축4 의 death 에 어떤 항도 게이트도 걸지 않으므로 그 판정은 `value_trap_axes` 와 `axis_verdicts` 에만 남고 결과에 영향이 없다. `schema.py` 도 거르지 않는다. 사람은 리포트에서 "축4 death" 를 보고 편입 가능을 함께 보게 된다. 프롬프트 위반으로 보고 `schema` 에서 거부하거나 note 로 "축 4 death 는 04 §2 에 정의가 없어 반영하지 않았다" 를 적어야 §2 에 맞는다.
3. **[위험 · VERIFIED] enum 밖 판정이 스키마 거부(exit 2)가 아니라 트레이스백이 된다.** `AxisVerdicts.__post_init__` 은 `ValueError` 를 던진다. `ClaudeCodeProvider` 는 enum 을 강제하지 않으므로 referee 가 `"Cycle"`·`"n/a"` 를 내면 `pipeline._judge` 에서 `ValueError` 가 나고, `cli.research` 는 `ThesisRejected`·`ProviderError` 만 잡으므로 종료 코드 2 가 아닌 트레이스백으로 끝난다. `pipeline._check_referee_shape` 는 `verdict` 키의 **존재**만 본다. 판정 값 검사를 그 함수로 옮기면 exit 2 경로로 들어온다(pipeline 리뷰와 같은 사안).
4. **[개선 · VERIFIED] docs/04 §3 의 "L4 에서 해당 종목 제외" 와 다르게 동작한다는 사실이 note 에만 있다.** `debt_24m_over_half` 는 자동 제외가 아니라 경고 플래그다. 모듈 docstring 4번과 note 가 이유(테마 단위 판정이라 어느 종목인지 모른다)를 밝히므로 은폐는 아니지만, docs/04 §3 본문은 여전히 "제외" 라고 적는다. 문서 쪽 단서가 필요하다.
5. **[좋은 점 · VERIFIED] 평가 순서가 docs/04 §3 의 "맨 윗줄이 선행 관문" 을 그대로 구현한다.** contested 가 death 기각보다 먼저 평가되고(`test_gate_contested_precedes_death_rejection`), 기각 사유 문자열(`why`)이 ruling 없음·refs 없음·refs 무효를 구분한다.
6. **[좋은 점 · VERIFIED] 판정하지 않은 축을 전부 센다.** `na = [a for a in AXES if getattr(verdicts, a) == "not_applicable"]` 를 note 로 올려, 5축 중 몇 축이 실제로 답했는지가 리포트에 보인다. 분기는 이 목록을 읽지 않아 판정에 영향이 없다.
7. **[좋은 점 · VERIFIED] 사망 상한을 유도로 둔다.** `CONF_CAP_ON_DEATH = PORTFOLIO_MIN_CONFIDENCE - DEATH_MARGIN` 이라 편입선이 움직여도 "사망은 편입선 아래" 가 깨지지 않는다. `basis.py` 에 같은 유도가 등록돼 있다.

## 테스트

- `tests/test_l3_gates.py`(25개): 확신도 항별·클립·사망 상한·축4 조건·contested 무감점·소표본/짧은 이력 1회, 게이트 각 분기(통과·편입선 미달·자동 기각·사망 상한·contested 보류/기각·선행·sign_split·secular·부채 플래그·적용 불가 조합), 배선 전후 산술 불변, `rejection_row` 형식, enum 강제, 적용 불가 전수 보고.
- `tests/test_l3_schema.py`·`tests/test_l3_pipeline.py` 가 재도출·파이프라인 경로로 간접 사용한다. `tests/test_basis.py` 가 `CONF_CAP_ON_DEATH` 유도를 잰다.
- **빈틈**: 관찰 1 의 note·항 동시 출력, 관찰 2 의 축2·축4 death 를 재는 테스트가 없다.
